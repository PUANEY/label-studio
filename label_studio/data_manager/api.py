"""This file and its contents are licensed under the Apache License 2.0. Please see the included NOTICE for copyright information and LICENSE for a copy of the license."""

import json
import logging
from urllib.parse import unquote

from core.current_request import CurrentContext
from core.permissions import ViewClassPermission, all_permissions
from core.utils.common import int_from_request, load_func
from core.utils.params import bool_from_request, cast_bool_from_str
from data_manager.actions import get_action_form, get_all_actions, perform_action
from core.mzs_i18n import normalize_locale, translate_dm_action_title
from data_manager.actions.data_columns import add_or_modify_columns_enabled, set_task_data_column_values
from data_manager.functions import accessible_projects, evaluate_predictions, get_prepare_params
from data_manager.managers import get_fields_for_evaluation, get_visible_data_column_keys
from data_manager.models import View
from data_manager.serializers import (
    DataManagerTaskSerializer,
    PrepareParamsRequestSerializer,
    TaskDataColumnResultSerializer,
    TaskDataColumnSerializer,
    TaskResultsSerializer,
    TaskStatusSerializer,
    ViewOrderSerializer,
    ViewRequestSerializer,
    ViewResetSerializer,
    ViewSerializer,
)
from django.conf import settings
from django.db import transaction
from django.db.models import Count, Max, Prefetch, Sum
from django.db.models.functions import Coalesce
from django.utils.decorators import method_decorator
from django_filters.rest_framework import DjangoFilterBackend
from drf_spectacular.types import OpenApiTypes
from drf_spectacular.utils import OpenApiExample, OpenApiParameter, OpenApiResponse, extend_schema
from fsm.serializer_fields import fsm_state_fields_enabled
from io_storages.functions import get_import_storage_link_prefetches
from mzs.access.legacy import LegacyAccessMixin, capable, enforced, purge_confirmation, require, require_project, scoped_projects
from projects.models import Project
from projects.serializers import ProjectSerializer
from rest_framework import generics, viewsets
from rest_framework.decorators import action
from rest_framework.exceptions import NotFound, PermissionDenied, ValidationError
from rest_framework.pagination import PageNumberPagination
from rest_framework.parsers import JSONParser
from rest_framework.response import Response
from rest_framework.views import APIView
from tasks.models import Annotation, Task
from tasks.ordering import (
    apply_annotation_ordering,
    get_task_children_prefetch,
    parse_annotations_ordering_request,
)
from users.list_mixins import UserListMixin, UsersListPagination
from users.list_query import ProjectUsersOptionsQuerySerializer
from users.models import User
from users.serializers import AnnotatorReviewerFirewall, UserSimpleSerializer

logger = logging.getLogger(__name__)


@extend_schema(exclude=True)
class ProjectUsersOptionsAPI(LegacyAccessMixin, UserListMixin, generics.ListAPIView):
    """Lightweight project-scoped users transport for Data Manager filter options."""

    legacy_methods = {'GET': ('projects.view', 'tasks.view')}
    legacy_object = (Project, 'pk', 'pk')

    action = 'list'
    pagination_class = UsersListPagination
    permission_required = all_permissions.projects_view
    serializer_class = UserSimpleSerializer
    list_query_serializer_class = ProjectUsersOptionsQuerySerializer

    def uses_list_filtering(self, request=None):
        return True

    def get_list_query_params(self):
        if not hasattr(self, '_list_query_params'):
            query_params = self.request.query_params.copy()
            query_params['project'] = self.kwargs['pk']
            serializer = self.list_query_serializer_class(data=query_params)
            serializer.is_valid(raise_exception=True)
            self._list_query_params = serializer.validated_data
        return self._list_query_params

    def get_queryset(self):
        organization = self.request.user.active_organization
        queryset = User.objects.filter(om_through__organization=organization)
        # FIT-2450: when column-scoping, keep soft-deleted org members so historical
        # predicate actors remain selectable via the column-candidate half of the
        # membership ∪ candidates union. Membership half still requires active OM
        # (see UserListMixin.filter_queryset).
        if 'column' not in self.request.query_params:
            queryset = queryset.filter(om_through__deleted_at__isnull=True)
        return queryset.distinct()

    def get_project(self, project_id):
        if not hasattr(self, '_project_users_project'):
            organization_id = self.request.user.active_organization_id
            project = generics.get_object_or_404(Project, pk=project_id, organization_id=organization_id)
            self.check_object_permissions(self.request, project)
            self._project_users_project = project
        return self._project_users_project

    def filter_queryset_by_project(self, queryset, project_id):
        project = self.get_project(project_id)
        get_user_ids_in_projects = load_func(settings.DATA_MANAGER_GET_PROJECT_USER_IDS)
        user_ids = get_user_ids_in_projects([project.id], project.organization_id)
        return queryset.filter(pk__in=user_ids)


@method_decorator(
    name='list',
    decorator=extend_schema(
        tags=['Data Manager'],
        summary='List views',
        description='List all views for a specific project.',
        parameters=[
            OpenApiParameter(name='project', type=OpenApiTypes.INT, location='query', description='Project ID'),
        ],
        extensions={
            'x-fern-sdk-group-name': 'views',
            'x-fern-sdk-method-name': 'list',
            'x-fern-audiences': ['public'],
        },
    ),
)
@method_decorator(
    name='create',
    decorator=extend_schema(
        tags=['Data Manager'],
        summary='Create view',
        description='Create a view for a specific project.',
        request=ViewRequestSerializer,
        responses={201: ViewSerializer},
        extensions={
            'x-fern-sdk-group-name': 'views',
            'x-fern-sdk-method-name': 'create',
            'x-fern-audiences': ['public'],
        },
    ),
)
@method_decorator(
    name='retrieve',
    decorator=extend_schema(
        tags=['Data Manager'],
        summary='Get view details',
        description='Get the details about a specific view in the data manager',
        parameters=[
            OpenApiParameter(name='id', type=OpenApiTypes.STR, location='path', description='View ID'),
        ],
        extensions={
            'x-fern-sdk-group-name': 'views',
            'x-fern-sdk-method-name': 'get',
            'x-fern-audiences': ['public'],
        },
    ),
)
@method_decorator(
    name='update',
    decorator=extend_schema(
        tags=['Data Manager'],
        summary='Put view',
        description='Overwrite view data with updated filters and other information for a specific project.',
        request=ViewRequestSerializer,
        parameters=[
            OpenApiParameter(name='id', type=OpenApiTypes.STR, location='path', description='View ID'),
        ],
        extensions={
            'x-fern-audiences': ['internal'],
        },
    ),
)
@method_decorator(
    name='partial_update',
    decorator=extend_schema(
        tags=['Data Manager'],
        summary='Update view',
        description='Update view data with additional filters and other information for a specific project.',
        parameters=[
            OpenApiParameter(name='id', type=OpenApiTypes.STR, location='path', description='View ID'),
        ],
        request=ViewRequestSerializer,
        responses={200: ViewSerializer},
        extensions={
            'x-fern-sdk-group-name': 'views',
            'x-fern-sdk-method-name': 'update',
            'x-fern-audiences': ['public'],
        },
    ),
)
@method_decorator(
    name='destroy',
    decorator=extend_schema(
        tags=['Data Manager'],
        summary='Delete view',
        description='Delete a specific view by ID.',
        parameters=[
            OpenApiParameter(name='id', type=OpenApiTypes.STR, location='path', description='View ID'),
        ],
        extensions={
            'x-fern-sdk-group-name': 'views',
            'x-fern-sdk-method-name': 'delete',
            'x-fern-audiences': ['public'],
        },
    ),
)
class ViewAPI(LegacyAccessMixin, viewsets.ModelViewSet):
    legacy_methods = {'GET': ('tasks.view',), **dict.fromkeys(('POST', 'PATCH', 'PUT', 'DELETE'), ('tasks.view', 'projects.change'))}
    queryset = View.objects.none()
    serializer_class = ViewSerializer
    filter_backends = [DjangoFilterBackend]
    filterset_fields = ['project']
    permission_required = ViewClassPermission(
        GET=all_permissions.views_view,
        POST=all_permissions.views_create,
        PATCH=all_permissions.views_change,
        PUT=all_permissions.views_change,
        DELETE=all_permissions.views_delete,
    )

    def get_serializer_class(self):
        if self.action == 'update_order':
            return ViewOrderSerializer
        return super().get_serializer_class()

    def perform_create(self, serializer):
        project = serializer.validated_data.get('project')
        if enforced():
            require_project(self.request, project.pk, 'tasks.view', 'projects.change')
        self.check_object_permissions(self.request, project)
        max_order = View.objects.filter(project=project).aggregate(Max('order'))['order__max']
        order = (max_order if max_order is not None else -1) + 1
        serializer.save(user=self.request.user, order=order)

    @extend_schema(
        tags=['Data Manager'],
        summary='Delete all project views',
        description='Delete all views for a specific project.',
        parameters=[
            OpenApiParameter(
                name='project',
                type=OpenApiTypes.INT,
                location='query',
                description='Project ID',
                required=True,
            ),
        ],
        extensions={
            'x-fern-sdk-group-name': 'views',
            'x-fern-sdk-method-name': 'delete_all',
            'x-fern-audiences': ['public'],
        },
    )
    @action(detail=False, methods=['delete'], permission_required=all_permissions.views_reset)
    def reset(self, request):
        # Note: OpenAPI 3.0 does not support request body for DELETE requests
        # see https://github.com/tfranzel/drf-spectacular/issues/431#issuecomment-862738643
        # as a hack for the SDK, fallback to query params if request body is empty
        serializer = ViewResetSerializer(
            data=request.data if 'project' in request.data else {'project': request.query_params.get('project')}
        )
        serializer.is_valid(raise_exception=True)
        project = generics.get_object_or_404(
            accessible_projects(request.user), pk=serializer.validated_data['project']
        )
        require_project(request, serializer.validated_data['project'], 'tasks.view', 'projects.change')
        self.check_object_permissions(request, project)
        queryset = self.filter_queryset(self.get_queryset()).filter(project=project)
        queryset.all().delete()
        return Response(status=204)

    @extend_schema(
        tags=['Data Manager'],
        summary='Update order of views',
        description='Update the order field of views based on the provided list of view IDs',
        request=ViewOrderSerializer,
        responses={200: OpenApiResponse(description='View order updated successfully')},
        extensions={
            'x-fern-sdk-group-name': 'views',
            'x-fern-sdk-method-name': 'update_order',
            'x-fern-audiences': ['public'],
        },
    )
    @action(detail=False, methods=['post'], url_path='order')
    def update_order(self, request):
        serializer = ViewOrderSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)

        project_id = serializer.validated_data['project']
        view_ids = serializer.validated_data['ids']

        require_project(request, project_id, 'tasks.view', 'projects.change')
        project = generics.get_object_or_404(accessible_projects(request.user), pk=project_id)
        self.check_object_permissions(request, project)

        queryset = self.filter_queryset(self.get_queryset()).filter(project=project)
        views = list(queryset.filter(id__in=view_ids))
        if enforced() and {view.pk for view in views} != set(view_ids):
            raise NotFound()

        # Update the order field for each view
        view_dict = {view.id: view for view in views}
        for order, view_id in enumerate(view_ids):
            if view_id in view_dict:
                view_dict[view_id].order = order

        # Bulk update views
        View.objects.bulk_update(views, ['order'])

        return Response(status=204)

    def perform_update(self, serializer):
        if enforced() and serializer.validated_data.get('project', serializer.instance.project) != serializer.instance.project:
            raise ValidationError({'project': 'The project cannot be changed.'})
        super().perform_update(serializer)

    def get_queryset(self):
        projects = scoped_projects(self.request) if enforced() else accessible_projects(self.request.user)
        queryset = View.objects.filter(project_id__in=projects.values('pk')).order_by('order', 'id')
        if enforced() and 'pk' in self.kwargs:
            view = generics.get_object_or_404(queryset, pk=self.kwargs['pk'])
            require_project(self.request, view.project_id, *self.legacy_methods[self.request.method.replace('HEAD', 'GET')])
        return queryset


def _paginator_with_known_count(paginator_class, count):
    def build(*args, **kwargs):
        paginator = paginator_class(*args, **kwargs)
        paginator.count = count
        return paginator

    return build


TASK_LIST_PRESET_STATUS = 'status'
TASK_LIST_PRESET_RESULTS = 'results'
TASK_LIST_PRESETS = (TASK_LIST_PRESET_STATUS, TASK_LIST_PRESET_RESULTS)
TASK_LIST_PRESET_TASK_COLUMNS = {
    TASK_LIST_PRESET_STATUS: ('id', 'created_at', 'updated_at'),
    TASK_LIST_PRESET_RESULTS: ('id', 'created_at', 'updated_at', 'data', 'project_id'),
}
TASK_LIST_PRESET_ANNOTATION_COLUMNS = {
    TASK_LIST_PRESET_STATUS: ('id', 'task_id', 'completed_by_id', 'was_cancelled'),
    TASK_LIST_PRESET_RESULTS: ('id', 'task_id', 'completed_by_id', 'was_cancelled', 'created_at', 'result'),
}


def get_task_list_preset(request):
    """Return `status` or `results` when the task list is requested with that `fields` preset."""
    params = getattr(request, 'query_params', None)
    if params is None:
        params = request.GET
    fields = params.get('fields')
    return fields if fields in TASK_LIST_PRESETS else None


def get_task_list_preset_page_size_max(preset):
    """Page size cap for a preset: never lower than the global cap, and none when there is no global cap."""
    global_max = settings.TASK_API_PAGE_SIZE_MAX
    if not global_max:
        return None
    if preset == TASK_LIST_PRESET_STATUS:
        return max(settings.TASK_API_STATUS_PAGE_SIZE_MAX, global_max)
    return max(settings.TASK_API_RESULTS_PAGE_SIZE_MAX, global_max)


class TaskPagination(PageNumberPagination):
    """Paginate DM task lists and compute annotation/prediction totals.

    Totals use a single Sum over denormalized ``Task.total_annotations`` /
    ``Task.total_predictions`` (via ``paginate_totals_queryset``). The old
    ``sync_paginate_queryset`` / ``async_paginate_queryset`` helpers that ran
    separate ``Prediction`` / ``Annotation`` COUNT queries over
    ``task_id__in=queryset`` were unused on the live path and removed (FIT-2416).
    """

    page_size = 100
    page_size_query_param = 'page_size'
    total_annotations = 0
    total_predictions = 0
    include_annotation_totals = True
    max_page_size = settings.TASK_API_PAGE_SIZE_MAX

    def _is_first_page(self, request):
        # Same conversion as Django's paginator; an invalid value is left to the paginator's 404
        try:
            return int(request.query_params.get(self.page_query_param) or 1) == 1
        except (TypeError, ValueError):
            return False

    def get_page_size(self, request):
        preset = get_task_list_preset(request)
        if preset is None:
            return super().get_page_size(request)
        try:
            page_size = int(request.query_params[self.page_size_query_param])
        except (KeyError, TypeError, ValueError):
            return self.page_size
        if page_size <= 0:
            return self.page_size
        cutoff = get_task_list_preset_page_size_max(preset)
        return min(page_size, cutoff) if cutoff else page_size

    def paginate_totals_queryset(self, queryset, request, view=None):
        # The annotation/prediction sums read every task row; presets return them on the first page only
        self.include_annotation_totals = get_task_list_preset(request) is None or self._is_first_page(request)
        aggregates = {'total': Count('id')}
        if self.include_annotation_totals:
            aggregates['total_annotations'] = Coalesce(Sum('total_annotations'), 0)
            aggregates['total_predictions'] = Coalesce(Sum('total_predictions'), 0)
        totals = queryset.values('id').aggregate(**aggregates)
        self.total_annotations = totals.get('total_annotations', 0)
        self.total_predictions = totals.get('total_predictions', 0)
        # Reuse the count from the totals aggregate: a separate paginator COUNT would re-run every
        # filter/order annotation (e.g. agreement, completed_at) over the whole filtered set again.
        self.django_paginator_class = _paginator_with_known_count(type(self).django_paginator_class, totals['total'])
        # Use .only('id') to avoid loading heavy task.data fields during pagination
        # Full task objects are loaded later with proper annotations
        id_only_queryset = queryset.only('id')
        return super().paginate_queryset(id_only_queryset, request, view)

    def paginate_queryset(self, queryset, request, view=None):
        return self.paginate_totals_queryset(queryset, request, view)

    def get_paginated_response_schema(self, schema):
        return {
            'type': 'object',
            'properties': {
                'tasks': schema,
                'total': {
                    'type': 'integer',
                    'description': 'Total number of tasks',
                    'example': 123,
                },
                'total_annotations': {
                    'type': 'integer',
                    'description': 'Total number of annotations. With `fields=status` or `fields=results`, '
                    'returned on the first page only',
                    'example': 456,
                },
                'total_predictions': {
                    'type': 'integer',
                    'description': 'Total number of predictions. With `fields=status` or `fields=results`, '
                    'returned on the first page only',
                    'example': 78,
                },
            },
            'required': ['tasks', 'total'],
        }

    def get_paginated_response(self, data):
        response = {}
        if self.include_annotation_totals:
            for field in getattr(self, 'mzs_visible_totals', ('total_annotations', 'total_predictions')):
                response[field] = getattr(self, field)
        response['total'] = self.page.paginator.count
        response['tasks'] = data
        return Response(response)


class TaskListAPI(LegacyAccessMixin, generics.ListCreateAPIView):
    legacy_methods = {'GET': ('tasks.view',)}
    task_serializer_class = DataManagerTaskSerializer
    permission_required = ViewClassPermission(
        GET=all_permissions.tasks_view,
        POST=all_permissions.tasks_change,
        PATCH=all_permissions.tasks_change,
        PUT=all_permissions.tasks_change,
        DELETE=all_permissions.tasks_delete,
    )
    pagination_class = TaskPagination

    def _ensure_state_field_for_evaluation(self, fields_for_evaluation, request):
        if not (CurrentContext.is_fsm_enabled() and fsm_state_fields_enabled()):
            return fields_for_evaluation

        fields_for_evaluation = list(fields_for_evaluation)
        if 'state' not in fields_for_evaluation:
            fields_for_evaluation.append('state')
        return fields_for_evaluation

    def get_task_serializer_context(self, request, project, queryset, prepare_params=None):
        all_fields = request.GET.get('fields', None) == 'all'  # false by default

        context = {
            'resolve_uri': bool_from_request(request.GET, 'resolve_uri', True),
            'request': request,
            'project': project,
            'drafts': all_fields,
            'predictions': all_fields,
            'annotations': all_fields,
            'annotations_ordering': parse_annotations_ordering_request(request),
        }
        if prepare_params is not None:
            visible_data_keys = get_visible_data_column_keys(prepare_params, request.user, request=request)
            if visible_data_keys is not None:
                context['dm_visible_data_keys'] = visible_data_keys
        return context

    def get_task_queryset(self, request, prepare_params):
        return Task.prepared.only_filtered(prepare_params=prepare_params)

    @staticmethod
    def prefetch(queryset, request=None):
        common = (
            'annotations__completed_by',
            'project',
            *get_import_storage_link_prefetches(),
            'file_upload',
        )
        if request:
            ordering = parse_annotations_ordering_request(request)
            annotation_children, prediction_children = get_task_children_prefetch(ordering)
            return queryset.prefetch_related(annotation_children, prediction_children, *common)
        return queryset.prefetch_related(
            'annotations',
            'predictions',
            *common,
        )

    # Query parameters that change which annotations or tasks fields=all returns, not supported by the presets
    preset_unsupported_params = ('review',)

    def validate_preset_request(self, request, preset):
        for name in self.preset_unsupported_params:
            value = request.GET.get(name, '').strip()
            try:
                enabled = cast_bool_from_str(value) if value else False
            except ValueError:
                enabled = True  # a non-boolean value such as with_comment=<id>
            if enabled:
                raise ValidationError({name: f'Not supported with fields={preset}.'})

    def get_preset_annotations_queryset(self, request, project, preset):
        columns = TASK_LIST_PRESET_ANNOTATION_COLUMNS[preset]
        annotations = Annotation.objects.only(*columns)
        if AnnotatorReviewerFirewall.is_active(request.user):
            # Anonymizing completed_by needs the user and its organization role
            annotations = annotations.select_related('completed_by').prefetch_related('completed_by__om_through')
        ordering = parse_annotations_ordering_request(request)
        return apply_annotation_ordering(annotations, ordering) if ordering else annotations.order_by('id')

    def get_preset_response(self, request, project, prepare_params, queryset, preset):
        page = self.paginate_queryset(queryset)
        ids = [task.id for task in page]
        resolve_uri = preset == TASK_LIST_PRESET_RESULTS and bool_from_request(request.GET, 'resolve_uri', True)

        tasks = (
            Task.objects.filter(id__in=ids)
            .only(*TASK_LIST_PRESET_TASK_COLUMNS[preset])
            .prefetch_related(
                Prefetch('annotations', queryset=self.get_preset_annotations_queryset(request, project, preset))
            )
        )
        if resolve_uri:
            tasks = tasks.prefetch_related(*get_import_storage_link_prefetches())
        tasks_by_ids = {task.id: task for task in tasks}
        page = [tasks_by_ids[_id] for _id in ids]

        context = {'request': request, 'project': project, 'resolve_uri': resolve_uri}
        if preset == TASK_LIST_PRESET_RESULTS:
            visible_data_keys = get_visible_data_column_keys(prepare_params, request.user, request=request)
            if visible_data_keys is not None:
                context['dm_visible_data_keys'] = visible_data_keys
            serializer = TaskResultsSerializer(page, many=True, context=context)
        else:
            serializer = TaskStatusSerializer(page, many=True, context=context)
        return self.get_paginated_response(serializer.data)

    def get(self, request):
        # get project
        view_pk = int_from_request(request.GET, 'view', 0) or int_from_request(request.data, 'view', 0)
        project_pk = int_from_request(request.GET, 'project', 0) or int_from_request(request.data, 'project', 0)
        if project_pk:
            project = generics.get_object_or_404(Project, pk=project_pk)
            self.check_object_permissions(request, project)
        elif view_pk:
            view = generics.get_object_or_404(View, pk=view_pk)
            project = view.project
            self.check_object_permissions(request, project)
        else:
            return Response({'detail': 'Neither project nor view id specified'}, status=404)
        require_project(request, project.pk, 'tasks.view')
        if enforced() and project_pk and view_pk:
            generics.get_object_or_404(View, pk=view_pk, project=project)
        if enforced():
            self.paginator.mzs_visible_totals = {
                field
                for field, code in (('total_annotations', 'annotations.view'), ('total_predictions', 'predictions.view'))
                if capable(request, code, project.pk)
            }
        preset = get_task_list_preset(request)
        if preset is not None:
            require_project(request, project.pk, 'annotations.view')
            self.validate_preset_request(request, preset)
        # get prepare params (from view or from payload directly)
        prepare_params = get_prepare_params(request, project)
        queryset = self.get_task_queryset(request, prepare_params)
        if preset is not None:
            return self.get_preset_response(request, project, prepare_params, queryset, preset)

        # paginated tasks
        page = self.paginate_queryset(queryset)

        # get request params
        all_fields = 'all' if request.GET.get('fields', None) == 'all' else None
        fields_for_evaluation = get_fields_for_evaluation(prepare_params, request.user, request=request)
        review = bool_from_request(self.request.GET, 'review', False)

        if review:
            fields_for_evaluation = ['annotators', 'reviewed']
            all_fields = None
        # If the response will expose task state, annotate it in bulk so FSMStateField does not
        # fall back to one current-state lookup per task during serialization.
        fields_for_evaluation = self._ensure_state_field_for_evaluation(fields_for_evaluation, request)
        if page is not None:
            ids = [task.id for task in page]  # page is a list already
            tasks = self.prefetch(
                Task.prepared.annotate_queryset(
                    Task.objects.filter(id__in=ids),
                    fields_for_evaluation=fields_for_evaluation,
                    all_fields=all_fields,
                    request=request,
                ),
                request,
            )

            tasks_by_ids = {task.id: task for task in tasks}
            # keep ids ordering
            page = [tasks_by_ids[_id] for _id in ids]

            # retrieve ML predictions if tasks don't have them
            if not review and project.evaluate_predictions_automatically and not enforced():
                # TODO MM TODO this needs a discussion, because I'd expect
                # people to retrieve manually instead on DM load, plus it
                # will slow down initial DM load
                # if project.retrieve_predictions_automatically is deprecated now and no longer used
                tasks_for_predictions = Task.objects.filter(id__in=ids, predictions__isnull=True)
                evaluate_predictions(tasks_for_predictions)
                [tasks_by_ids[_id].refresh_from_db() for _id in ids]

            context = self.get_task_serializer_context(self.request, project, tasks, prepare_params=prepare_params)
            serializer = self.task_serializer_class(page, many=True, context=context)
            return self.get_paginated_response(serializer.data)
        # all tasks
        if project.evaluate_predictions_automatically and not enforced():
            evaluate_predictions(queryset.filter(predictions__isnull=True))
        queryset = Task.prepared.annotate_queryset(
            queryset, fields_for_evaluation=fields_for_evaluation, all_fields=all_fields, request=request
        )
        context = self.get_task_serializer_context(self.request, project, queryset, prepare_params=prepare_params)
        serializer = self.task_serializer_class(queryset, many=True, context=context)
        return Response(serializer.data)


@method_decorator(
    name='get',
    decorator=extend_schema(
        tags=['Data Manager'],
        summary='Get data manager columns',
        description=(
            'Retrieve the data manager columns available for the tasks in a specific project. '
            'For more details, see [GET api/actions](api:GET/api/dm/actions/).'
        ),
        parameters=[
            OpenApiParameter(
                name='project',
                type=OpenApiTypes.INT,
                location='query',
                description='Project ID',
                required=True,
            )
        ],
        responses={
            200: OpenApiResponse(
                description='Columns retrieved successfully',
                examples=[
                    OpenApiExample(
                        name='response',
                        value={
                            'columns': [
                                {
                                    'id': 'id',
                                    'title': 'ID',
                                    'type': 'Number',
                                    'help': 'Task ID',
                                    'target': 'tasks',
                                    'visibility_defaults': {'explore': True, 'labeling': False},
                                    'project_defined': False,
                                },
                                {
                                    'id': 'completed_at',
                                    'title': 'Completed',
                                    'type': 'Datetime',
                                    'target': 'tasks',
                                    'help': 'Latest annotation time, set once the task has all required annotations',
                                    'visibility_defaults': {'explore': True, 'labeling': False},
                                    'project_defined': False,
                                },
                                # ... other columns ...
                            ]
                        },
                        media_type='application/json',
                    )
                ],
            ),
            400: OpenApiResponse(description='Invalid project ID supplied'),
            404: OpenApiResponse(description='Project not found'),
        },
        extensions={
            'x-fern-audiences': ['internal'],
        },
    ),
)
class ProjectColumnsAPI(LegacyAccessMixin, APIView):
    legacy_methods = {'GET': ()}
    permission_required = all_permissions.projects_view

    def get(self, request):
        pk = int_from_request(request.GET, 'project', 0 if enforced() else 1)
        require_project(request, pk, 'projects.view', 'tasks.view')
        project = generics.get_object_or_404(Project, pk=pk)
        self.check_object_permissions(request, project)
        GET_ALL_COLUMNS = load_func(settings.DATA_MANAGER_GET_ALL_COLUMNS)
        data = GET_ALL_COLUMNS(project, request.user)
        return Response(data)


@method_decorator(
    name='get',
    decorator=extend_schema(
        tags=['Data Manager'],
        summary='Get project state',
        description='Retrieve the project state for the data manager.',
        extensions={
            'x-fern-audiences': ['internal'],
        },
    ),
)
class ProjectStateAPI(LegacyAccessMixin, APIView):
    legacy_methods = {'GET': ()}
    permission_required = all_permissions.projects_view

    def get(self, request):
        pk = int_from_request(request.GET, 'project', 0 if enforced() else 1)
        require_project(request, pk, 'projects.view', 'tasks.view')
        project = generics.get_object_or_404(Project.objects.with_counts(fields=['finished_task_number']), pk=pk)
        self.check_object_permissions(request, project)
        data = ProjectSerializer(project, context={'request': request}).data

        data.update(
            {
                'can_delete_tasks': capable(request, 'tasks.bulk_delete', pk) if enforced() else True,
                'can_manage_annotations': capable(request, 'annotations.change', pk) if enforced() else True,
                'can_manage_tasks': capable(request, 'tasks.change', pk) if enforced() else True,
                'source_syncing': False,
                'target_syncing': False,
                'task_count': project.tasks.count(),
                'annotation_count': Annotation.objects.filter(project=project).count(),
                'config_has_control_tags': len(project.get_parsed_config()) > 0,
            }
        )
        if enforced() and not capable(request, 'annotations.view', pk):
            data.pop('annotation_count', None)
        return Response(data)


DM_ACTION_CAPABILITIES = {
    'next_task': ('annotations.create',),
    'retrieve_tasks_predictions': ('prelabel.run', 'predictions.manage'),
    'predictions_to_annotations': ('predictions.view', 'annotations.create'),
    'delete_tasks': ('tasks.bulk_delete',),
    'delete_tasks_annotations': ('annotations.delete',),
    'delete_tasks_predictions': ('predictions.manage',),
    'add_data_field': ('tasks.change', 'projects.change'),
    'remove_duplicates': ('tasks.bulk_delete', 'annotations.change', 'projects.change'),
    'cache_labels': ('annotations.view', 'tasks.change'),
    'propagate_annotations': ('annotations.view', 'annotations.create'),
    'rename_labels': ('annotations.change', 'projects.change'),
}
DM_PURGE_ACTIONS = {'delete_tasks', 'delete_tasks_annotations', 'delete_tasks_predictions'}
DM_EXPLICIT_SELECTION_ACTIONS = DM_PURGE_ACTIONS | {'remove_duplicates'}


def permitted_dm_action(request, project, action_id):
    codes = DM_ACTION_CAPABILITIES.get(action_id)
    return codes is not None and all(capable(request, code, project.pk) for code in codes)


def explicit_dm_selection(request):
    # Stored views provide filters and ordering, but never authorize destructive selection.
    try:
        payload = json.loads(unquote(request.GET['query'])) if 'query' in request.GET else request.data
        selected = payload.get('selectedItems')
        if isinstance(selected, str):
            selected = json.loads(selected)
    except (ValueError, AttributeError) as exc:
        raise ValidationError('Invalid selectedItems.') from exc
    if selected is None or (isinstance(selected, dict) and selected.get('all') is True):
        return None
    ids = selected.get('included') if isinstance(selected, dict) and selected.get('all') is False else None
    if not isinstance(ids, list) or not ids or any(type(pk) is not int or pk <= 0 for pk in ids):
        raise ValidationError('A nonempty list of explicit task IDs is required.')
    return set(ids)


@method_decorator(
    name='get',
    decorator=extend_schema(
        tags=['Data Manager'],
        summary='Get actions',
        description='Retrieve all the registered actions with descriptions that data manager can use.',
        parameters=[
            OpenApiParameter(
                name='project',
                type=OpenApiTypes.INT,
                location='query',
                description='Project ID',
                required=True,
            ),
        ],
        responses={
            200: OpenApiResponse(
                description='Actions retrieved successfully',
                response={
                    'type': 'array',
                    'title': 'Action list',
                    'description': 'List of available actions',
                    'items': {
                        'type': 'object',
                        'title': 'Action',
                        'properties': {
                            'id': {'type': 'string', 'title': 'Action ID'},
                            'title': {'type': 'string', 'title': 'Title'},
                            'order': {'type': 'integer', 'title': 'Order'},
                            'permission': {
                                'oneOf': [
                                    {'type': 'string'},
                                    {
                                        'type': 'array',
                                        'items': {'type': 'string'},
                                        'description': 'List of permissions (user needs any all of them)',
                                    },
                                ]
                            },
                            'experimental': {'type': 'boolean', 'title': 'Experimental'},
                            'dialog': {
                                'type': 'object',
                                'title': 'Dialog',
                                'properties': {
                                    'title': {'type': 'string', 'title': 'Title', 'nullable': True},
                                    'text': {'type': 'string', 'title': 'Text', 'nullable': True},
                                    'type': {'type': 'string', 'title': 'Type', 'nullable': True},
                                    'form': {
                                        'type': 'array',
                                        'title': 'Form',
                                        'items': {'type': 'object'},
                                        'nullable': True,
                                    },
                                },
                            },
                        },
                    },
                },
                examples=[
                    OpenApiExample(
                        name='response',
                        value=[
                            {
                                'id': 'predictions_to_annotations',
                                'title': 'Create Annotations From Predictions',
                                'order': 91,
                                'permission': 'tasks.change',
                                'experimental': False,
                                'dialog': {
                                    'title': 'Create Annotations From Predictions',
                                    'text': 'Create annotations from predictions using selected predictions set for each selected task. Your account will be assigned as an owner to those annotations.',
                                    'type': 'confirm',
                                    'form': None,
                                },
                            }
                        ],
                        media_type='application/json',
                    ),
                ],
            )
        },
        extensions={
            'x-fern-sdk-group-name': 'actions',
            'x-fern-sdk-method-name': 'list',
            'x-fern-audiences': ['public'],
        },
    ),
)
@method_decorator(
    name='post',
    decorator=extend_schema(
        tags=['Data Manager'],
        summary='Post actions',
        description=(
            'Perform a Data Manager action with the selected tasks and filters. '
            'Note: More complex actions require additional parameters in the request body. '
            'Call `GET api/actions?project=<id>` to explore them. <br>'
            'Example: `GET api/actions?id=delete_tasks&project=1`'
        ),
        request=PrepareParamsRequestSerializer,
        parameters=[
            OpenApiParameter(
                name='id',
                type=OpenApiTypes.STR,
                location='query',
                description='Action name ID, see the full list of actions in the `GET api/actions` request',
                enum=[
                    'retrieve_tasks_predictions',
                    'predictions_to_annotations',
                    'remove_duplicates',
                    'delete_tasks',
                    'delete_ground_truths',
                    'delete_tasks_annotations',
                    'delete_tasks_reviews',
                    'delete_tasks_predictions',
                    'delete_reviewers',
                    'delete_annotators',
                ],
                required=True,
            ),
            OpenApiParameter(
                name='project',
                type=OpenApiTypes.INT,
                location='query',
                description='Project ID',
                required=True,
            ),
            OpenApiParameter(
                name='view',
                type=OpenApiTypes.INT,
                location='query',
                description='View ID (optional, it has higher priority than filters, '
                'selectedItems and ordering from the request body payload)',
            ),
        ],
        responses={200: OpenApiResponse(description='Action performed successfully')},
        extensions={
            'x-fern-sdk-group-name': 'actions',
            'x-fern-sdk-method-name': 'create',
            'x-fern-audiences': ['public'],
        },
    ),
)
class ProjectActionsAPI(LegacyAccessMixin, APIView):
    legacy_methods = {'GET': (), 'POST': ()}
    permission_required = ViewClassPermission(
        GET=all_permissions.projects_view,
        POST=all_permissions.projects_view,
    )

    def get(self, request):
        pk = int_from_request(request.GET, 'project', 0)
        require_project(request, pk, 'tasks.view')
        project = generics.get_object_or_404(Project, pk=pk)
        self.check_object_permissions(request, project)
        actions = get_all_actions(request.user, project)
        if enforced():
            actions = [action for action in actions if permitted_dm_action(request, project, action['id'])]
        # 定开：按 action id + mzs_locale cookie 翻译标题；未登记的 action 保留服务端英文 title。
        locale = normalize_locale(request.COOKIES.get('mzs_locale'))
        for action in actions:
            localized = translate_dm_action_title(action.get('id'), locale)
            if localized:
                action['title'] = localized
        return Response(actions)

    def post(self, request):
        pk = int_from_request(request.GET, 'project', 0)
        require_project(request, pk, 'tasks.view')
        project = generics.get_object_or_404(Project, pk=pk)
        self.check_object_permissions(request, project)

        action_id = request.GET.get('id')
        selected_ids = None
        if enforced():
            if action_id not in DM_ACTION_CAPABILITIES or action_id not in settings.DATA_MANAGER_ACTIONS:
                raise PermissionDenied()
            if action_id in DM_EXPLICIT_SELECTION_ACTIONS:
                selected_ids = explicit_dm_selection(request)
                if selected_ids is None:
                    if action_id in DM_PURGE_ACTIONS:
                        require(request, 'projects.purge', project_id=pk)
                        return purge_confirmation()
                    raise ValidationError('A nonempty list of explicit task IDs is required.')
            if not permitted_dm_action(request, project, action_id):
                raise PermissionDenied()
            # next_task is intentionally hidden. For other entries preserve the existing
            # discovery restrictions, including experimental and feature flags.
            if action_id != 'next_task' and action_id not in {a['id'] for a in get_all_actions(request.user, project)}:
                raise PermissionDenied()
            if selected_ids is not None and Task.objects.filter(project=project, pk__in=selected_ids).count() != len(selected_ids):
                raise NotFound()
            if action_id == 'delete_tasks_annotations' and not capable(request, 'projects.change', pk):
                if str(request.data.get('annotator')) != str(request.user.pk):
                    raise PermissionDenied()

        if enforced() and action_id == 'propagate_annotations':
            generics.get_object_or_404(
                Annotation, pk=request.data.get('source_annotation_id'), project=project, task__project=project
            )
        # keep ordering only when needed, otherwise drop to avoid expensive sorts/annotations
        prepare_params = get_prepare_params(request, project)
        if action_id in ['next_task', 'remove_duplicates']:
            queryset = Task.prepared.only_filtered(prepare_params=prepare_params)
        else:
            prepare_params.ordering = []
            queryset = Task.prepared.only_filtered(prepare_params=prepare_params)
            queryset = queryset.order_by()

        if selected_ids is not None:
            queryset = queryset.filter(pk__in=selected_ids)
            if action_id in DM_PURGE_ACTIONS and queryset.count() == project.tasks.count():
                require(request, 'projects.purge', project_id=pk)
                return purge_confirmation()

        # wrong action id
        if action_id is None:
            response = {'detail': 'No action id "' + str(action_id) + '", use ?id=<action-id>'}
            return Response(response, status=422)

        # perform action and return the result dict
        kwargs = {'request': request, 'prepare_params': prepare_params}
        if enforced() and action_id in {'predictions_to_annotations', 'propagate_annotations'}:
            with transaction.atomic():
                task_ids = list(
                    project.tasks.filter(pk__in=queryset.order_by().values('pk'))
                    .order_by('pk').select_for_update().values_list('pk', flat=True)
                )
                result = perform_action(action_id, project, project.tasks.filter(pk__in=task_ids), request.user, **kwargs)
        else:
            result = perform_action(action_id, project, queryset, request.user, **kwargs)
        code = result.pop('response_code', 200)

        return Response(result, status=code)


@method_decorator(
    name='post',
    decorator=extend_schema(
        tags=['Tasks'],
        summary='Set a data column on tasks',
        description=(
            'Set one `task.data` key to a different value for each listed task of the project, in one synchronous '
            'request. Only that key of the listed tasks is written: other keys and other tasks are not touched, and '
            'a new column is created on the listed tasks only (the "Add or Update Columns" Data Manager action, in '
            'contrast, writes `null` into every other task when it adds a column). The column then appears in the '
            'Data Manager. All values are validated first; if any is invalid, nothing is written. The response lists '
            'the tasks that were updated and the requested IDs that are not tasks of this project. Requires the '
            'same permission and feature flag as the "Add or Update Columns" action. Values are not checked against '
            'the labeling configuration or a custom interface input schema. If an "Add or Update Columns" action '
            'that adds the same column is still running in the background, it can overwrite the values with `null`.'
        ),
        operation_id='api_projects_tasks_data_column_create',
        parameters=[
            OpenApiParameter(
                name='id',
                type=OpenApiTypes.INT,
                location='path',
                description='A unique integer value identifying this project.',
            ),
        ],
        request=TaskDataColumnSerializer,
        responses={
            200: OpenApiResponse(response=TaskDataColumnResultSerializer, description='Values set'),
            400: OpenApiResponse(description='Invalid column name or values; nothing was written'),
            403: OpenApiResponse(description='No permission, or "Add or Update Columns" is disabled'),
            404: OpenApiResponse(description='Project not found'),
        },
        examples=[
            OpenApiExample(
                name='request',
                value={
                    'column_name': 'customer_feedback',
                    'value_type': 'String',
                    'values': {'101': 'Box 3 is missing', '102': 'OK', '999': 'Unknown task'},
                },
                request_only=True,
            ),
            OpenApiExample(
                name='response',
                value={'updated_task_ids': [101, 102], 'not_found_task_ids': [999]},
                response_only=True,
            ),
        ],
        extensions={
            'x-fern-sdk-group-name': 'tasks',
            'x-fern-sdk-method-name': 'set_data_column',
            'x-fern-audiences': ['public'],
        },
    ),
)
class ProjectTaskDataColumnAPI(LegacyAccessMixin, APIView):
    legacy_methods = {'POST': ('tasks.change', 'projects.change')}
    legacy_object = (Project, 'pk', 'pk')
    parser_classes = (JSONParser,)
    permission_required = ViewClassPermission(POST=all_permissions.projects_change)

    def post(self, request, pk):
        project = generics.get_object_or_404(Project.objects.for_user(request.user), pk=pk)
        self.check_object_permissions(request, project)
        if not add_or_modify_columns_enabled(project):
            raise PermissionDenied('Add or Update Columns is not enabled for this organization.')

        serializer = TaskDataColumnSerializer(data=request.data)
        serializer.is_valid(raise_exception=True)
        if enforced():
            ids = serializer.validated_data['values'].keys()
            if Task.objects.filter(project=project, pk__in=ids).count() != len(ids):
                raise NotFound()
        result = set_task_data_column_values(
            project, serializer.validated_data['column_name'], serializer.validated_data['values']
        )
        return Response(TaskDataColumnResultSerializer(result).data)


@method_decorator(
    name='get',
    decorator=extend_schema(
        tags=['Data Manager'],
        summary='Get action form',
        description='Get the form configuration for a specific action.',
        parameters=[
            OpenApiParameter(
                name='project',
                type=OpenApiTypes.INT,
                location='query',
                description='Project ID',
                required=True,
            )
        ],
        responses={
            200: OpenApiResponse(
                description='Action form configuration returned successfully',
                response={
                    'type': 'object',
                    'description': 'Form configuration object',
                },
            )
        },
        extensions={
            'x-fern-audiences': ['internal'],
        },
    ),
)
class ProjectActionsFormAPI(LegacyAccessMixin, APIView):
    legacy_methods = {'GET': ()}
    permission_required = ViewClassPermission(
        GET=all_permissions.projects_view,
    )

    def get(self, request, action_id):
        pk = int_from_request(request.GET, 'project', 0)
        require_project(request, pk, 'tasks.view')
        project = generics.get_object_or_404(Project, pk=pk)
        if enforced() and (
            not permitted_dm_action(request, project, action_id)
            or action_id not in {a['id'] for a in get_all_actions(request.user, project)}
        ):
            raise PermissionDenied()
        self.check_object_permissions(request, project)

        form = get_action_form(action_id, project, request.user)
        return Response(form)
