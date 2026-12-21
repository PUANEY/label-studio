import django_filters
from core.permissions import ViewClassPermission, all_permissions
from django.db.models import Q
from django.utils.decorators import method_decorator
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from mzs.access.legacy import capable, enforced
from projects import models as project_models
from rest_framework import generics
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import Webhook, WebhookAction
from .serializers import WebhookSerializer, WebhookSerializerForUpdate


def _current_organization_id(request):
    user = request.user
    if (
        not user.is_authenticated
        or not user.is_active
        or not user.active_organization_id
        or getattr(request, 'embed_project_id', None) is not None
    ):
        raise PermissionDenied()
    return user.active_organization_id


def _can_configure_webhook(request, project_id=None):
    if project_id is None:
        return capable(request, 'system.users.manage')
    return capable(request, 'projects.view', project_id) and capable(request, 'projects.change', project_id)


def _filter_projects(request):
    projects = project_models.Project.objects.all()
    if enforced() and request is not None:
        return projects.filter(organization_id=_current_organization_id(request))
    return projects


class WebhookFilterSet(django_filters.FilterSet):
    project = django_filters.ModelChoiceFilter(field_name='project', queryset=_filter_projects, null_label='isnull')


@method_decorator(
    name='get',
    decorator=extend_schema(
        tags=['Webhooks'],
        summary='List all webhooks',
        description='List all webhooks set up for your organization.',
        parameters=[
            OpenApiParameter(
                name='project',
                type=OpenApiTypes.STR,
                location='query',
                description='Project ID',
            ),
        ],
        extensions={
            'x-fern-sdk-group-name': 'webhooks',
            'x-fern-sdk-method-name': 'list',
            'x-fern-audiences': ['public'],
        },
    ),
)
@method_decorator(
    name='post',
    decorator=extend_schema(
        tags=['Webhooks'],
        summary='Create a webhook',
        description='Create a webhook for your organization.',
        extensions={
            'x-fern-sdk-group-name': 'webhooks',
            'x-fern-sdk-method-name': 'create',
            'x-fern-audiences': ['public'],
        },
    ),
)
class WebhookListAPI(generics.ListCreateAPIView):
    queryset = Webhook.objects.all()
    serializer_class = WebhookSerializer
    permission_classes = [IsAuthenticated]
    filter_backends = [DjangoFilterBackend]
    filterset_class = WebhookFilterSet
    permission_required = ViewClassPermission(
        GET=all_permissions.webhooks_view,
        POST=all_permissions.webhooks_change,
    )

    def get_queryset(self):
        if not enforced():
            return Webhook.objects.filter(organization=self.request.user.active_organization)
        if getattr(self, 'swagger_fake_view', False):
            return Webhook.objects.none()
        org_id = _current_organization_id(self.request)
        queryset = Webhook.objects.filter(organization_id=org_id)
        project_ids = (
            queryset.filter(project__organization_id=org_id).order_by().values_list('project_id', flat=True).distinct()
        )
        allowed = Q(project_id__in=[pk for pk in project_ids if _can_configure_webhook(self.request, pk)])
        if _can_configure_webhook(self.request):
            allowed |= Q(project__isnull=True)
        return queryset.filter(allowed)

    def perform_create(self, serializer):
        project = serializer.validated_data.get('project')
        if enforced():
            org_id = _current_organization_id(self.request)
            if project is None:
                if not _can_configure_webhook(self.request):
                    raise PermissionDenied()
            else:
                if project.organization_id != org_id:
                    raise NotFound('Project not found.')
                if not _can_configure_webhook(self.request, project.pk) or not project.has_permission(self.request.user):
                    raise PermissionDenied()
            serializer.save(organization_id=org_id)
            return
        if project is None or project.organization_id != self.request.user.active_organization.id:
            raise NotFound('Project not found.')
        if not project.has_permission(self.request.user):
            raise PermissionDenied('You do not have permission to create webhooks for this project.')
        serializer.save(organization=self.request.user.active_organization)


@method_decorator(
    name='get',
    decorator=extend_schema(
        tags=['Webhooks'],
        summary='Get webhook info',
        extensions={
            'x-fern-sdk-group-name': 'webhooks',
            'x-fern-sdk-method-name': 'get',
            'x-fern-audiences': ['public'],
        },
    ),
)
@method_decorator(
    name='put',
    decorator=extend_schema(
        tags=['Webhooks'],
        summary='Save webhook info',
        request=WebhookSerializerForUpdate,
        extensions={
            'x-fern-audiences': ['internal'],
        },
    ),
)
@method_decorator(
    name='patch',
    decorator=extend_schema(
        tags=['Webhooks'],
        summary='Update webhook info',
        request=WebhookSerializerForUpdate,
        extensions={
            'x-fern-sdk-group-name': 'webhooks',
            'x-fern-sdk-method-name': 'update',
            'x-fern-audiences': ['public'],
        },
    ),
)
@method_decorator(
    name='delete',
    decorator=extend_schema(
        tags=['Webhooks'],
        summary='Delete webhook info',
        extensions={
            'x-fern-sdk-group-name': 'webhooks',
            'x-fern-sdk-method-name': 'delete',
            'x-fern-audiences': ['public'],
        },
    ),
)
class WebhookAPI(generics.RetrieveUpdateDestroyAPIView):
    queryset = Webhook.objects.all()
    serializer_class = WebhookSerializer
    permission_classes = [IsAuthenticated]
    permission_required = ViewClassPermission(
        GET=all_permissions.webhooks_view,
        PATCH=all_permissions.webhooks_change,
        PUT=all_permissions.webhooks_change,
        DELETE=all_permissions.webhooks_change,
    )

    def get_serializer_class(self):
        if self.request.method in ['PUT', 'PATCH']:
            return WebhookSerializerForUpdate
        return super().get_serializer_class()

    def get_queryset(self):
        if enforced() and not getattr(self, 'swagger_fake_view', False):
            return Webhook.objects.filter(organization_id=_current_organization_id(self.request))
        return Webhook.objects.filter(organization=self.request.user.active_organization)

    def get_object(self):
        webhook = super().get_object()
        if enforced():
            if webhook.project_id is not None and webhook.project.organization_id != webhook.organization_id:
                raise NotFound()
            if not _can_configure_webhook(self.request, webhook.project_id):
                raise NotFound()
        return webhook


@method_decorator(
    name='get',
    decorator=extend_schema(
        tags=['Webhooks'],
        summary='Get all webhook actions',
        description='Get descriptions of all available webhook actions to set up webhooks.',
        responses={
            200: OpenApiResponse(
                description='Object with webhook action descriptions.',
                response={
                    'type': 'object',
                    'properties': {
                        action: {
                            'type': 'object',
                            'properties': {
                                'name': {'type': 'string'},
                                'description': {'type': 'string'},
                                'key': {'type': 'string'},
                                'organization-only': {'type': 'boolean'},
                            },
                            'required': ['name', 'description', 'key', 'organization-only'],
                        }
                        for action in WebhookAction.ACTIONS.keys()
                    },
                },
            ),
        },
        parameters=[
            OpenApiParameter(
                name='organization-only',
                location='query',
                description='organization-only or not',
                type=OpenApiTypes.BOOL,
            )
        ],
        extensions={
            'x-fern-sdk-group-name': 'webhooks',
            'x-fern-sdk-method-name': 'info',
            'x-fern-audiences': ['public'],
        },
    ),
)
class WebhookInfoAPI(APIView):
    permission_classes = [AllowAny]

    def get(self, request, *args, **kwargs):
        allowed_org_actions = True
        if enforced():
            org_id = _current_organization_id(request)
            allowed_org_actions = _can_configure_webhook(request)
            if not allowed_org_actions:
                project_ids = project_models.Project.objects.filter(organization_id=org_id).values_list('pk', flat=True)
                if not any(_can_configure_webhook(request, pk) for pk in project_ids.iterator()):
                    raise PermissionDenied()
        result = {
            key: {
                'name': value['name'],
                'description': value['description'],
                'key': value['key'],
                'organization-only': value.get('organization-only', False),
            }
            for key, value in WebhookAction.ACTIONS.items()
            if allowed_org_actions or not value.get('organization-only', False)
        }
        organization_only = request.query_params.get('organization-only')
        if organization_only is not None:
            organization_only = organization_only == 'true'
            result = {
                key: value
                for key, value in result.items()
                if value.get('organization-only', False) == organization_only
            }
        return Response(data=result)
