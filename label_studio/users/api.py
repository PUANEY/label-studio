"""This file and its contents are licensed under the Apache License 2.0. Please see the included NOTICE for copyright information and LICENSE for a copy of the license."""

import logging
from os.path import join

from core.permissions import ViewClassPermission, all_permissions
from django import forms
from django.conf import settings
from django.db import transaction
from django.http import FileResponse, Http404
from django.utils.cache import add_never_cache_headers
from django.utils.decorators import method_decorator
from django.views.static import serve
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiParameter, OpenApiResponse, extend_schema
from mzs.access.legacy import enforced, require
from mzs.access.services import current_members, revoke_member
from organizations.models import OrganizationMember
from projects.models import ProjectHotkeyPreference
from rest_framework import generics, viewsets
from rest_framework.authtoken.models import Token
from rest_framework.decorators import action
from rest_framework.exceptions import APIException, MethodNotAllowed, NotFound, PermissionDenied
from rest_framework.parsers import FormParser, JSONParser, MultiPartParser
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from users.functions import can_read_avatar, check_avatar
from users.hotkeys import get_hotkey_project
from users.models import User
from users.serializers import HotkeysSerializer, UserSerializer, UserSerializerUpdate, WhoAmIUserSerializer
from users.step_up import require_step_up, verify_password

logger = logging.getLogger(__name__)


@method_decorator(
    name='update',
    decorator=extend_schema(
        tags=['Users'],
        summary='Save user details',
        description="""
    Save details for a specific user, such as their name or contact information, in Label Studio.
    """,
        parameters=[
            OpenApiParameter(name='id', type=OpenApiTypes.INT, location='path', description='User ID'),
        ],
        request=UserSerializer,
        extensions={
            'x-fern-audiences': ['internal'],
        },
    ),
)
@method_decorator(
    name='list',
    decorator=extend_schema(
        tags=['Users'],
        summary='List users',
        description='List the users that exist on the Label Studio server.',
        extensions={
            'x-fern-sdk-group-name': 'users',
            'x-fern-sdk-method-name': 'list',
            'x-fern-audiences': ['public'],
        },
    ),
)
@method_decorator(
    name='create',
    decorator=extend_schema(
        tags=['Users'],
        summary='Create new user',
        description='Create a user in Label Studio.',
        request=UserSerializer,
        responses={201: UserSerializer},
        extensions={
            'x-fern-sdk-group-name': 'users',
            'x-fern-sdk-method-name': 'create',
            'x-fern-audiences': ['public'],
        },
    ),
)
@method_decorator(
    name='retrieve',
    decorator=extend_schema(
        tags=['Users'],
        summary='Get user info',
        description='Get info about a specific Label Studio user, based on the user ID.',
        parameters=[
            OpenApiParameter(name='id', type=OpenApiTypes.INT, location='path', description='User ID'),
        ],
        request=None,
        responses={200: UserSerializer},
        extensions={
            'x-fern-sdk-group-name': 'users',
            'x-fern-sdk-method-name': 'get',
            'x-fern-audiences': ['public'],
        },
    ),
)
@method_decorator(
    name='partial_update',
    decorator=extend_schema(
        tags=['Users'],
        summary='Update user details',
        description="""
        Update details for a specific user, such as their name or contact information, in Label Studio.
        """,
        parameters=[
            OpenApiParameter(name='id', type=OpenApiTypes.INT, location='path', description='User ID'),
        ],
        request=UserSerializerUpdate,
        responses={200: UserSerializer},
        extensions={
            'x-fern-sdk-group-name': 'users',
            'x-fern-sdk-method-name': 'update',
            'x-fern-audiences': ['public'],
        },
    ),
)
@method_decorator(
    name='destroy',
    decorator=extend_schema(
        tags=['Users'],
        summary='Delete user',
        description='Delete a specific Label Studio user.',
        parameters=[
            OpenApiParameter(name='id', type=OpenApiTypes.INT, location='path', description='User ID'),
        ],
        request=None,
        extensions={
            'x-fern-sdk-group-name': 'users',
            'x-fern-sdk-method-name': 'delete',
            'x-fern-audiences': ['public'],
        },
    ),
)
class UserAPI(viewsets.ModelViewSet):
    serializer_class = UserSerializer
    permission_required = ViewClassPermission(
        GET=all_permissions.organizations_change,
        PUT=all_permissions.organizations_change,
        POST=all_permissions.organizations_change,
        PATCH=all_permissions.organizations_view,
        DELETE=all_permissions.organizations_change,
    )
    http_method_names = ['get', 'post', 'head', 'patch', 'delete']

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if not enforced():
            return
        require(request)
        if not request.user.is_active:
            raise PermissionDenied()
        own_profile = self.action in {'retrieve', 'partial_update', 'avatar'} and kwargs.get('pk') == str(
            request.user.pk
        )
        if self.action == 'avatar' and not own_profile:
            raise NotFound()
        if not own_profile:
            require(request, 'system.users.manage')
        if self.action == 'partial_update' and not own_profile:
            # Profile fields belong to the global account, so a single organization
            # cannot edit a user shared with another organization.
            target = self.get_object()
            if (
                target.active_organization_id != request.user.active_organization_id
                or OrganizationMember.objects.filter(user=target, deleted_at__isnull=True)
                .exclude(organization_id=request.user.active_organization_id)
                .exists()
            ):
                raise PermissionDenied('Edit shared accounts through their own profile')

    def get_permissions(self):
        if enforced():
            # get_queryset scopes objects, including self-service without a membership.
            return [IsAuthenticated()]
        return super().get_permissions()

    def get_queryset(self):
        user = self.request.user
        if enforced():
            if self.action in {'retrieve', 'partial_update'} and self.kwargs.get('pk') == str(user.pk):
                return User.objects.filter(pk=user.pk)
            return User.objects.filter(pk__in=current_members(user.active_organization_id).values('user_id'))
        return User.objects.filter(organizations=user.active_organization)

    @extend_schema(exclude=True)
    @action(detail=True, methods=['delete', 'post'], permission_required=all_permissions.avatar_any)
    def avatar(self, request, pk, format=None):
        if request.method == 'POST':
            try:
                avatar = check_avatar(request.FILES)
            except forms.ValidationError as e:
                return Response({'detail': '; '.join(e.messages)}, status=400)
            request.user.avatar = avatar
            request.user.save()
            return Response({'detail': 'avatar saved'}, status=200)

        elif request.method == 'DELETE':
            request.user.avatar = None
            request.user.save()
            return Response(status=204)

    def get_serializer_class(self):
        if self.request.method in {'PUT', 'PATCH'}:
            return UserSerializerUpdate
        return super().get_serializer_class()

    def get_serializer_context(self):
        context = super(UserAPI, self).get_serializer_context()
        context['user'] = self.request.user
        return context

    def update(self, request, *args, **kwargs):
        return super(UserAPI, self).update(request, *args, **kwargs)

    def list(self, request, *args, **kwargs):
        return super(UserAPI, self).list(request, *args, **kwargs)

    def create(self, request, *args, **kwargs):
        if enforced() and 'active_organization' in request.data:
            if str(request.data['active_organization']) != str(request.user.active_organization_id):
                raise PermissionDenied('Users can only be created in the current organization')
        return super(UserAPI, self).create(request, *args, **kwargs)

    def perform_create(self, serializer):
        organization = self.request.user.active_organization
        if enforced():
            with transaction.atomic():
                instance = serializer.save(active_organization=organization)
                if organization.add_user(instance) is None:
                    raise PermissionDenied()
        else:
            instance = serializer.save()
            organization.add_user(instance)

    def retrieve(self, request, *args, **kwargs):
        return super(UserAPI, self).retrieve(request, *args, **kwargs)

    def partial_update(self, request, *args, **kwargs):
        # Reject protected fields before persisting any part of the request.
        read_only_fields = self.get_serializer_class().Meta.read_only_fields
        if enforced():
            read_only_fields = (*read_only_fields, 'active_organization')
        for field in read_only_fields:
            if field in request.data:
                raise MethodNotAllowed('PATCH', detail=f'Cannot update read-only field: {field}')

        result = super(UserAPI, self).partial_update(request, *args, **kwargs)

        # newsletters
        if 'allow_newsletters' in request.data and kwargs.get('pk') == str(request.user.pk):
            user = User.objects.get(id=request.user.id)  # we need an updated user
            request.user.advanced_json = {  # request.user instance will be unchanged in request all the time
                'email': user.email,
                'allow_newsletters': user.allow_newsletters,
                'update-notifications': 1,
                'new-user': 0,
            }
        return result

    def destroy(self, request, *args, **kwargs):
        if enforced():
            target = self.get_object()
            revoke_member(request, request.user.active_organization_id, target.pk, by_user=True)
            return Response(status=204)
        return super(UserAPI, self).destroy(request, *args, **kwargs)

    def perform_destroy(self, instance):
        if instance.has_organization:
            # created_by is SET_NULL: deleting the owner breaks organization administration irreversibly
            raise PermissionDenied('The organization owner cannot be deleted')
        if not self.request.user.own_organization:
            # Removing a member is owner-only (MemberHasOwnerPermission), hard delete must not be weaker
            raise PermissionDenied('Only the organization owner can delete users')
        super(UserAPI, self).perform_destroy(instance)


@extend_schema(exclude=True)
class AvatarFileAPI(APIView):
    http_method_names = ['get', 'head']
    permission_classes = ()

    def get(self, request, path):
        if not enforced():
            if settings.CLOUD_FILE_STORAGE_ENABLED:
                raise Http404()
            return serve(request._request, path, document_root=join(settings.MEDIA_ROOT, settings.AVATAR_PATH))

        require(request)
        owner = User.objects.filter(avatar=f'{settings.AVATAR_PATH}/{path}').first()
        if owner is None or not can_read_avatar(request.user, owner, request=request):
            raise NotFound()
        try:
            response = FileResponse(owner.avatar.open('rb'))
        except FileNotFoundError as exc:
            raise NotFound() from exc
        response['X-Content-Type-Options'] = 'nosniff'
        response['Content-Security-Policy'] = "sandbox; default-src 'none'"
        add_never_cache_headers(response)
        return response


@method_decorator(
    name='post',
    decorator=extend_schema(
        tags=['Users'],
        summary='Reset user token',
        description='Reset the user token for the current user.',
        request=None,
        responses={
            201: OpenApiResponse(
                description='User token response',
                response={
                    'type': 'object',
                    'properties': {'token': {'type': 'string'}},
                },
            )
        },
        extensions={
            'x-fern-sdk-group-name': 'users',
            'x-fern-sdk-method-name': 'reset_token',
            'x-fern-audiences': ['public'],
        },
    ),
)
class UserResetTokenAPI(APIView):
    parser_classes = (JSONParser, FormParser, MultiPartParser)
    queryset = User.objects.all()
    permission_required = all_permissions.users_token_any

    def post(self, request, *args, **kwargs):
        require_step_up(request)
        user = request.user
        token = user.reset_token()
        logger.debug(f'New token for user {user.pk} is {token.key}')
        return Response({'token': token.key}, status=201)


@method_decorator(
    name='get',
    decorator=extend_schema(
        tags=['Users'],
        summary='Get user token',
        description='Get a user token to authenticate to the API as the current user.',
        request=None,
        responses={
            200: OpenApiResponse(
                description='User token response',
                response={
                    'type': 'object',
                    'properties': {'detail': {'type': 'string'}},
                },
            )
        },
        extensions={
            'x-fern-sdk-group-name': 'users',
            'x-fern-sdk-method-name': 'get_token',
            'x-fern-audiences': ['public'],
        },
    ),
)
class UserGetTokenAPI(APIView):
    parser_classes = (JSONParser,)
    permission_required = all_permissions.users_token_any

    def get(self, request, *args, **kwargs):
        require_step_up(request)
        user = request.user
        token = Token.objects.get(user=user)
        return Response({'token': str(token)}, status=200)


@extend_schema(exclude=True)
class UserStepUpAPI(APIView):
    """Confirm the current password to unlock step-up protected actions for this browser session."""

    parser_classes = (JSONParser,)
    permission_required = all_permissions.users_token_any

    def post(self, request, *args, **kwargs):
        verify_password(request, request.data.get('current_password'))
        return Response(status=204)


@method_decorator(
    name='get',
    decorator=extend_schema(
        tags=['Users'],
        summary='Retrieve my user',
        description='Retrieve details of the account that you are using to access the API.',
        request=None,
        responses={200: WhoAmIUserSerializer},
        extensions={
            'x-fern-sdk-group-name': 'users',
            'x-fern-sdk-method-name': 'whoami',
            'x-fern-audiences': ['public'],
        },
    ),
)
class UserWhoAmIAPI(generics.RetrieveAPIView):
    parser_classes = (JSONParser, FormParser, MultiPartParser)
    queryset = User.objects.all()
    permission_classes = (IsAuthenticated,)
    serializer_class = WhoAmIUserSerializer

    def get_object(self):
        return self.request.user

    def get(self, request, *args, **kwargs):
        return super(UserWhoAmIAPI, self).get(request, *args, **kwargs)


_hotkey_project_parameter = OpenApiParameter(
    name='project',
    type=OpenApiTypes.INT,
    location=OpenApiParameter.QUERY,
    required=False,
    description='Project ID for a personal project-specific hotkey override. Omit for account defaults.',
)

_hotkey_access_error_responses = {
    401: OpenApiResponse(description='Authentication credentials were not provided or are invalid.'),
    403: OpenApiResponse(description='The user does not have access to the requested project.'),
    404: OpenApiResponse(description='The project does not exist in the user’s active organization.'),
    500: OpenApiResponse(description='An unexpected server error occurred.'),
}


@method_decorator(
    name='patch',
    decorator=extend_schema(
        tags=['Users'],
        summary='Update user hotkeys',
        description=(
            'Update the current user’s account hotkeys, or their personal override for the optional project scope.'
        ),
        parameters=[_hotkey_project_parameter],
        request=HotkeysSerializer,
        responses={
            200: HotkeysSerializer,
            400: OpenApiResponse(description='The project parameter or hotkey payload is invalid.'),
            **_hotkey_access_error_responses,
        },
        extensions={
            'x-fern-sdk-group-name': 'users',
            'x-fern-sdk-method-name': 'update_hotkeys',
            'x-fern-audiences': ['public'],
        },
    ),
)
@method_decorator(
    name='get',
    decorator=extend_schema(
        tags=['Users'],
        summary='Get user hotkeys',
        description=(
            'Retrieve the current user’s account hotkeys, or their stored personal override for the optional '
            'project scope.'
        ),
        parameters=[_hotkey_project_parameter],
        request=None,
        responses={
            200: HotkeysSerializer,
            400: OpenApiResponse(description='The project parameter is invalid.'),
            **_hotkey_access_error_responses,
        },
        extensions={
            'x-fern-sdk-group-name': 'users',
            'x-fern-sdk-method-name': 'get_hotkeys',
            'x-fern-audiences': ['public'],
        },
    ),
)
class UserHotkeysAPI(APIView):
    permission_classes = [IsAuthenticated]
    parser_classes = (JSONParser, FormParser, MultiPartParser)

    def get(self, request, *args, **kwargs):
        """Retrieve the current user's hotkeys configuration"""
        if getattr(request.user, 'is_view_only', False):
            raise PermissionDenied('View-Only users cannot access hotkeys')

        try:
            project = get_hotkey_project(request.user, request.query_params.get('project'))
            if project is None:
                custom_hotkeys = request.user.custom_hotkeys or {}
            else:
                custom_hotkeys = (
                    ProjectHotkeyPreference.objects.filter(user=request.user, project=project)
                    .values_list('custom_hotkeys', flat=True)
                    .first()
                    or {}
                )

            serializer = HotkeysSerializer(data={'custom_hotkeys': custom_hotkeys})
            if serializer.is_valid():
                return Response(serializer.validated_data, status=200)
            else:
                # If stored data is invalid, return empty config
                logger.warning(f'Invalid hotkeys data for user {request.user.pk}: {serializer.errors}')
                return Response({'custom_hotkeys': {}}, status=200)

        except APIException:
            raise
        except Exception:
            logger.exception(f'Error retrieving hotkeys for user {request.user.pk}')
            return Response({'error': 'Failed to retrieve hotkeys configuration'}, status=500)

    def patch(self, request, *args, **kwargs):
        """Update the current user's hotkeys configuration"""
        if getattr(request.user, 'is_view_only', False):
            raise PermissionDenied('View-Only users cannot access hotkeys')

        serializer = HotkeysSerializer(data=request.data)

        if not serializer.is_valid():
            return Response({'error': 'Invalid hotkeys configuration', 'details': serializer.errors}, status=400)

        try:
            project = get_hotkey_project(request.user, request.query_params.get('project'))
            custom_hotkeys = serializer.validated_data['custom_hotkeys']

            if project is None:
                request.user.custom_hotkeys = custom_hotkeys
                request.user.save(update_fields=['custom_hotkeys'])
            elif custom_hotkeys:
                ProjectHotkeyPreference.objects.update_or_create(
                    user=request.user,
                    project=project,
                    defaults={'custom_hotkeys': custom_hotkeys},
                )
            else:
                ProjectHotkeyPreference.objects.filter(
                    user=request.user,
                    project=project,
                ).delete()

            logger.info(f'Updated hotkeys for user {request.user.pk}')

            return Response(serializer.validated_data, status=200)

        except APIException:
            raise
        except Exception:
            logger.exception(f'Error updating hotkeys for user {request.user.pk}')
            return Response({'error': 'Failed to update hotkeys configuration'}, status=500)
