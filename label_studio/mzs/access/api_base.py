import re
from uuid import uuid4

from django.db import transaction
from django.http import Http404
from jwt_auth.auth import TokenAuthenticationPhaseout
from organizations.models import Organization
from rest_framework import serializers
from rest_framework.authentication import SessionAuthentication
from rest_framework.exceptions import APIException, NotAuthenticated, PermissionDenied
from rest_framework.pagination import PageNumberPagination
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView, exception_handler

from .models import AccessAudit, AccessReplay, OrganizationAccess
from .policy import effective_member, permission_codes


class AccessError(APIException):
    def __init__(self, code, message, status_code=409):
        self.status_code = status_code
        super().__init__(message, code)


class StrictInput(serializers.Serializer):
    def to_internal_value(self, data):
        if isinstance(data, dict):
            unknown = set(data) - set(self.fields)
            if unknown:
                raise serializers.ValidationError({name: 'Unknown field.' for name in sorted(unknown)})
        return super().to_internal_value(data)


def validated(serializer_class, data, *, partial=False):
    serializer = serializer_class(data=data, partial=partial)
    serializer.is_valid(raise_exception=True)
    return serializer.validated_data


class AccessPage(PageNumberPagination):
    page_size = 20
    page_size_query_param = 'page_size'
    max_page_size = 100


class MzsSessionAuthentication(SessionAuthentication):
    def enforce_csrf(self, request):
        raw_request = request._request
        if getattr(raw_request, 'is_jwt', False):
            # The existing JWT middleware authenticated the header and applied its org policy.
            return
        # Core DisableCSRF opts API routes out. MZS session writes explicitly opt back in.
        raw_request._dont_enforce_csrf_checks = False
        super().enforce_csrf(request)


class AccessView(APIView):
    authentication_classes = [TokenAuthenticationPhaseout, MzsSessionAuthentication]
    permission_classes = [IsAuthenticated]
    capability = 'member'

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        self.authorize()

    def authorize(self):
        self.member = effective_member(self.request.user)
        self.codes = permission_codes(self.member)
        if (
            self.member is None
            or getattr(self.request, 'embed_project_id', None) is not None
            or (self.capability != 'member' and self.capability not in self.codes)
        ):
            raise PermissionDenied()
        self.org_id = self.member.organization_id

    def handle_exception(self, exc):
        response = exception_handler(exc, self.get_exception_handler_context())
        if response is None:
            return super().handle_exception(exc)
        if response.status_code == 401 and not (header := self.get_authenticate_header(self.request)):
            response.status_code = 403
        elif response.status_code == 401 and header:
            response['WWW-Authenticate'] = header
        fields = response.data if isinstance(exc, serializers.ValidationError) else None
        defaults = {
            400: 'INVALID_PARAMETER',
            401: 'AUTHENTICATION_REQUIRED',
            403: 'PERMISSION_DENIED',
            404: 'NOT_FOUND',
            405: 'INVALID_PARAMETER',
            415: 'INVALID_PARAMETER',
            429: 'RATE_LIMITED',
        }
        code = (
            str(exc.detail.code)
            if isinstance(exc, AccessError)
            else defaults.get(response.status_code, 'INVALID_PARAMETER')
        )
        if isinstance(exc, NotAuthenticated):
            code = 'AUTHENTICATION_REQUIRED'
        message = 'Invalid parameters.' if fields else str(response.data.get('detail', code))
        error = dict(code=code, message=message, request_id=uuid4().hex)
        if fields:
            error['fields'] = fields
        response.data = {'error': error}
        response.exception = True
        return response

    def page(self, queryset, serialize):
        query = self.request.query_params
        for name, maximum in (('page', None), ('page_size', 100)):
            if name in query and (
                not re.fullmatch(r'[0-9]{1,10}', query[name])
                or int(query[name]) < 1
                or (maximum and int(query[name]) > maximum)
            ):
                raise serializers.ValidationError({name: 'Invalid pagination value.'})
        pager = AccessPage()
        page = pager.paginate_queryset(queryset, self.request, view=self)
        return pager.get_paginated_response([serialize(item) for item in page])

    def version(self, current):
        supplied = self.request.headers.get('If-Match', '')
        if not re.fullmatch(r'"[0-9]+"', supplied):
            raise serializers.ValidationError({'If-Match': 'A quoted resource version is required.'})
        if supplied != f'"{current}"':
            raise AccessError('VERSION_CONFLICT', 'Resource version changed.')

    @transaction.atomic
    def mutate(self, operation, *, replay=False, additional_capability=None):
        Organization.objects.select_for_update().get(pk=self.org_id)
        self.authorize()
        if additional_capability and additional_capability not in self.codes:
            raise PermissionDenied()
        record = None
        if replay:
            key = self.request.headers.get('Idempotency-Key', '').strip()
            if not key or len(key) > 255:
                raise serializers.ValidationError({'Idempotency-Key': 'A key of at most 255 characters is required.'})
            action = f'{self.request.method} {self.request.path.rstrip("/")}'
            body = self.request.data
            entry = dict(organization_id=self.org_id, actor=self.request.user, action=action, key=key)
            record = AccessReplay.objects.filter(**entry).first()
            if record:
                if record.body != body:
                    raise AccessError('IDEMPOTENCY_CONFLICT', 'This key was already used for a different request.')
                return Response(record.response['data'], status=record.response['status'])
        response = operation()
        if replay:
            AccessReplay.objects.create(
                **entry, body=body, response=dict(data=response.data, status=response.status_code)
            )
        return response

    def audit(self, action, pk, before, after):
        access, _ = OrganizationAccess.objects.get_or_create(organization_id=self.org_id)
        access.version += 1
        access.save(update_fields=['version'])
        AccessAudit.objects.create(
            organization_id=self.org_id,
            actor=self.request.user,
            action=action,
            object_id=pk,
            before=before,
            after=after,
            access_version=access.version,
        )

    @staticmethod
    def lookup(queryset, pk):
        if pk is None or not 0 < int(pk) <= 2**63 - 1:
            raise Http404
        item = queryset.filter(pk=pk).first()
        if item is None:
            raise Http404
        return item
