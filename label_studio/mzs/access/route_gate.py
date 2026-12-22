"""B1 admission control for resolved Django views when MZS access is enforced."""

from django.conf import settings
from django.http import JsonResponse
from django.utils.deprecation import MiddlewareMixin

# Each entry pins a ResolverMatch.route, handler, and supported methods. Keep
# this registry explicit even for views with a legacy authorization mixin.
# A trailing ! marks auth and self-service routes unavailable to embed tokens.
_ROUTES = r"""
# Core shell, static assets, and probes
^$ | core.views.main | GET
^tasks/?$ | core.views.main | GET
^(?:projects(?:/create)?|projects/[^/]+/data/[^/]+|models|deliveries|system(?:/(?:users|roles|menus))?|user/account(?:/.*)?)/?$ | core.views.main | GET
^models/ | organizations.views.simple_view | GET
^sw\.js$ | core.views.static_file_with_host_resolver.<locals>.serve_file | GET
^sw-fallback\.js$ | core.views.static_file_with_host_resolver.<locals>.serve_file | GET
^favicon\.ico$ | django.views.generic.base.RedirectView | GET
^label-studio-frontend/(?P<path>.*)$ | core.utils.static_serve.serve | GET
^dm/(?P<path>.*)$ | core.utils.static_serve.serve | GET
^react-app/(?P<path>.*)$ | core.utils.static_serve.serve | GET
^static/(?P<path>.*)$ | core.utils.static_serve.serve | GET
version/ | core.views.version_page | GET
health/ | core.views.health | GET
metrics/ | core.views.metrics | GET
samples/time-series.csv | core.views.samples_time_series | GET
samples/paragraphs.json | core.views.samples_paragraphs | GET
docs/ | django.views.generic.base.RedirectView | GET
heidi-tips/ | core.views.heidi_tips | GET
__lsa/ | core.views.collect_metrics | GET POST

# Authentication and self-service
^user/login/ | users.views.user_login | GET POST!
^password-reset/ | users.views.GuestPasswordResetView | GET POST!
^password-reset | users.views.GuestPasswordResetView | GET POST!
^password-reset/done/ | django.contrib.auth.views.PasswordResetDoneView | GET!
^user/reset/<uidb64>/<token>/ | django.contrib.auth.views.PasswordResetConfirmView | GET POST!
^user/signup/ | users.views.user_signup | GET POST!
^user/account/ | users.views.user_account | GET POST!
^user/reauthenticate/ | users.views.user_reauthenticate | GET POST!
^user/account/<sub_path> | users.views.user_account | GET POST!
^logout/?$ | users.views.logout | GET POST!
^api/current-user/reset-token/ | users.api.UserResetTokenAPI | POST!
^api/current-user/token | users.api.UserGetTokenAPI | GET!
^api/current-user/step-up | users.api.UserStepUpAPI | POST!
^api/current-user/whoami | users.api.UserWhoAmIAPI | GET!
# Product tour reads use the authenticated user. Updates accept a writable user field.
^api/current-user/product-tour | users.product_tours.api.ProductTourAPI | GET!
^api/current-user/hotkeys/ | users.api.UserHotkeysAPI | GET PATCH!
# Account tabs read token availability, while organization-wide updates stay gated.
^api/jwt/settings | jwt_auth.views.JWTSettingsAPI | GET!
^api/token/ | jwt_auth.views.LSAPITokenView | GET POST!
^api/token/refresh/ | jwt_auth.views.DecoratedTokenRefreshView | POST!
^api/token/blacklist/ | jwt_auth.views.LSTokenBlacklistView | POST!
^api/token/rotate/ | jwt_auth.views.LSAPITokenRotateView | POST!

# Legacy user directory, profile and avatar routes
^api/users/$ | users.api.UserAPI | GET POST!
^api/users\.(?P<format>[a-z0-9]+)/?$ | users.api.UserAPI | GET POST!
^api/users/(?P<pk>[^/.]+)/$ | users.api.UserAPI | GET PATCH DELETE!
^api/users/(?P<pk>[^/.]+)\.(?P<format>[a-z0-9]+)/?$ | users.api.UserAPI | GET PATCH DELETE!
^api/users/(?P<pk>[^/.]+)/avatar/$ | users.api.UserAPI | POST DELETE!
^api/users/(?P<pk>[^/.]+)/avatar\.(?P<format>[a-z0-9]+)/?$ | users.api.UserAPI | POST DELETE!
^data/avatars/(?P<path>.*)$ | users.api.AvatarFileAPI | GET!

# MZS access API
api/mzs/v1/me/access/?$ | mzs.access.me_api.MeAccess | GET OPTIONS
api/mzs/v1/me/preferences/?$ | mzs.access.me_api.MePreferences | GET PATCH OPTIONS
api/mzs/v1/system/users/?$ | mzs.access.users_api.Users | GET POST OPTIONS
api/mzs/v1/system/users/(?P<pk>[0-9]{1,19})/?$ | mzs.access.users_api.Users | GET PATCH DELETE OPTIONS
api/mzs/v1/system/roles/?$ | mzs.access.roles_api.Roles | GET POST OPTIONS
api/mzs/v1/system/roles/(?P<pk>[0-9]{1,19})/?$ | mzs.access.roles_api.Roles | GET PATCH DELETE OPTIONS
api/mzs/v1/system/roles/(?P<pk>[0-9]{1,19})/permissions/?$ | mzs.access.roles_api.RolePermissionView | PUT OPTIONS
api/mzs/v1/system/menus/?$ | mzs.access.menus_api.Menus | GET POST OPTIONS
api/mzs/v1/system/menus/(?P<pk>[0-9]{1,19})/?$ | mzs.access.menus_api.MenuDetail | PATCH DELETE OPTIONS

# MZS jobs API
api/mzs/v1/projects/(?P<pk>[0-9]{1,19})/delivery-formats/?$ | mzs.delivery.api.DeliveryFormats | GET OPTIONS
api/mzs/v1/deliveries/?$ | mzs.delivery.api.DeliveryList | GET POST OPTIONS
api/mzs/v1/deliveries/(?P<pk>[0-9a-fA-F-]{36})/?$ | mzs.delivery.api.DeliveryDetail | GET DELETE OPTIONS
api/mzs/v1/deliveries/(?P<pk>[0-9a-fA-F-]{36})/files/(?P<kind>[^/]+)/?$ | mzs.delivery.api.DeliveryDownload | GET OPTIONS
api/mzs/v1/jobs/?$ | mzs.jobs.api.JobList | GET OPTIONS
api/mzs/v1/jobs/dismiss-terminal/?$ | mzs.jobs.api.DismissTerminal | POST OPTIONS
api/mzs/v1/jobs/(?P<pk>[0-9a-fA-F-]{36})/?$ | mzs.jobs.api.JobDetail | GET OPTIONS
api/mzs/v1/jobs/(?P<pk>[0-9a-fA-F-]{36})/actions/?$ | mzs.jobs.api.JobActions | POST OPTIONS

# MZS overview and project operations API
api/mzs/v1/overview/?$ | mzs.overview.api.Overview | GET OPTIONS
api/mzs/v1/projects/?$ | mzs.project_ops.api.ProjectList | GET POST OPTIONS
api/mzs/v1/projects/(?P<pk>[0-9]{1,19})/?$ | mzs.project_ops.api.ProjectDetail | GET OPTIONS
api/mzs/v1/projects/(?P<pk>[0-9]{1,19})/workbench/start/?$ | mzs.project_ops.api.WorkbenchStart | POST OPTIONS
api/mzs/v1/projects/(?P<pk>[0-9]{1,19})/purge-preview/?$ | mzs.project_ops.api.PurgePreview | POST OPTIONS
api/mzs/v1/projects/(?P<pk>[0-9]{1,19})/purges/?$ | mzs.project_ops.api.PurgeSubmit | POST OPTIONS

# MZS model registry, compatibility, binding and prelabel policy API
api/mzs/v1/models/?$ | mzs.model_registry.api.ModelList | GET POST OPTIONS
api/mzs/v1/models/(?P<pk>[0-9]{1,19})/?$ | mzs.model_registry.api.ModelDetail | GET PATCH DELETE OPTIONS
api/mzs/v1/models/(?P<pk>[0-9]{1,19})/checks/?$ | mzs.model_registry.api.ModelChecks | POST OPTIONS
api/mzs/v1/models/(?P<pk>[0-9]{1,19})/checks/(?P<check_id>[0-9a-fA-F-]{36})/?$ | mzs.model_registry.api.ModelCheckDetail | GET OPTIONS
api/mzs/v1/models/(?P<pk>[0-9]{1,19})/compatibility/?$ | mzs.model_registry.api.ModelCompatibility | POST OPTIONS
api/mzs/v1/projects/(?P<pk>[0-9]{1,19})/model-binding/?$ | mzs.model_registry.api.ProjectModelBindingView | GET PUT OPTIONS
api/mzs/v1/projects/(?P<pk>[0-9]{1,19})/prelabels/preview/?$ | mzs.prelabel.api.PrelabelPreview | POST OPTIONS
api/mzs/v1/projects/(?P<pk>[0-9]{1,19})/prelabels/?$ | mzs.prelabel.api.PrelabelSubmit | POST OPTIONS
api/mzs/v1/projects/(?P<pk>[0-9]{1,19})/tasks/(?P<task_id>[0-9]{1,19})/prelabels/?$ | mzs.prelabel.api.TaskPrelabel | POST OPTIONS
api/mzs/v1/projects/(?P<pk>[0-9]{1,19})/prelabel-policy/?$ | mzs.model_registry.api.ProjectPrelabelPolicyView | GET PUT OPTIONS

# Projects, tasks, data manager, imports, and exports
^projects/ | projects.views.project_list | GET
^projects/<int:pk>/settings/ | projects.views.project_settings | GET
^projects/<int:pk>/settings/<sub_path> | projects.views.project_settings | GET
^api/projects/ | projects.api.ProjectListAPI | GET POST
^api/projects/<int:pk>/ | projects.api.ProjectAPI | GET PATCH PUT DELETE
^api/projects/counts/ | projects.api.ProjectCountsListAPI | GET
^api/projects/<int:pk>/next/ | projects.api.ProjectNextTaskAPI | GET
^api/projects/<int:pk>/label-stream-history/ | projects.api.LabelStreamHistoryAPI | GET
^api/projects/<int:pk>/label-stream-counts/ | projects.api.LabelStreamCountsAPI | GET
^api/projects/validate/ | projects.api.LabelConfigValidateAPI | POST
^api/projects/<int:pk>/validate/ | projects.api.ProjectLabelConfigValidateAPI | POST
^api/projects/<int:pk>/summary/ | projects.api.ProjectSummaryAPI | GET
^api/projects/<int:pk>/summary/reset/ | projects.api.ProjectSummaryResetAPI | POST
^api/projects/<int:pk>/imports/ | projects.api.ProjectImportListAPI | GET
^api/projects/<int:pk>/imports/<int:import_pk>/ | projects.api.ProjectImportAPI | GET
^api/projects/<int:pk>/reimports/ | projects.api.ProjectReimportListAPI | GET
^api/projects/<int:pk>/reimports/<int:reimport_pk>/ | projects.api.ProjectReimportAPI | GET
^api/projects/<int:pk>/tasks/ | projects.api.ProjectTaskListAPI | GET DELETE
^api/projects/<int:pk>/sample-task/ | projects.api.ProjectSampleTask | GET POST
^api/projects/<int:pk>/model-versions/ | projects.api.ProjectModelVersions | GET DELETE
^api/projects/<int:pk>/annotators/ | projects.api.ProjectAnnotatorsAPI | GET
^api/templates/ | projects.api.TemplateListAPI | GET
^api/import/file-upload/<int:pk> | data_import.api.FileUploadAPI | GET PATCH PUT DELETE
^api/projects/<int:pk>/tasks/bulk/ | data_import.api.TasksBulkCreateAPI | POST
^api/projects/<int:pk>/import | data_import.api.ImportAPI | POST
^api/projects/<int:pk>/import/predictions | data_import.api.ImportPredictionsAPI | POST
^api/projects/<int:pk>/reimport | data_import.api.ReImportAPI | POST
^api/projects/<int:pk>/file-uploads | data_import.api.FileUploadListAPI | GET DELETE
^api/dm/views/$ | data_manager.api.ViewAPI | GET POST
^api/dm/views\.(?P<format>[a-z0-9]+)/?$ | data_manager.api.ViewAPI | GET POST
^api/dm/views/reset/$ | data_manager.api.ViewAPI | DELETE
^api/dm/views/reset\.(?P<format>[a-z0-9]+)/?$ | data_manager.api.ViewAPI | DELETE
^api/dm/views/order/$ | data_manager.api.ViewAPI | POST
^api/dm/views/order\.(?P<format>[a-z0-9]+)/?$ | data_manager.api.ViewAPI | POST
^api/dm/views/(?P<pk>[^/.]+)/$ | data_manager.api.ViewAPI | GET PATCH PUT DELETE
^api/dm/views/(?P<pk>[^/.]+)\.(?P<format>[a-z0-9]+)/?$ | data_manager.api.ViewAPI | GET PATCH PUT DELETE
^api/dm/columns/ | data_manager.api.ProjectColumnsAPI | GET
^api/dm/projects/<int:pk>/user-options/ | data_manager.api.ProjectUsersOptionsAPI | GET
^api/dm/project/ | data_manager.api.ProjectStateAPI | GET
^api/dm/actions/ | data_manager.api.ProjectActionsAPI | GET POST
^api/dm/actions/<str:action_id>/form/ | data_manager.api.ProjectActionsFormAPI | GET
^api/projects/<int:pk>/tasks/data-column/ | data_manager.api.ProjectTaskDataColumnAPI | POST
^projects/<int:pk>/ | data_manager.views.task_page | GET
^projects/<int:pk>/data/ | data_manager.views.task_page | GET
^projects/<int:pk>/data/import | data_manager.views.task_page | GET
^projects/<int:pk>/data/export | data_manager.views.task_page | GET
^api/label_links/$ | labels_manager.api.LabelLinkAPI | GET
^api/label_links\.(?P<format>[a-z0-9]+)/?$ | labels_manager.api.LabelLinkAPI | GET
^api/projects/<int:pk>/export | data_export.api.ExportAPI | GET
^api/projects/<int:pk>/export/formats | data_export.api.ExportFormatsListAPI | GET
^api/projects/<int:pk>/export/files | data_export.api.ProjectExportFiles | GET
^api/projects/<int:pk>/exports/ | data_export.api.ExportListAPI | GET POST
^api/projects/<int:pk>/exports/<int:export_pk> | data_export.api.ExportDetailAPI | GET DELETE
^api/projects/<int:pk>/exports/<int:export_pk>/download | data_export.api.ExportDownloadAPI | GET
^api/projects/<int:pk>/exports/<int:export_pk>/convert | data_export.api.ExportConvertAPI | POST
^api/auth/export/ | data_export.api.ProjectExportFilesAuthCheck | GET
^api/tasks/ | tasks.api.TaskListAPI | GET POST
^api/tasks/<int:pk>/ | tasks.api.TaskAPI | GET PATCH PUT DELETE
^api/tasks/<int:pk>/annotations/ | tasks.api.AnnotationsListAPI | GET POST
^api/tasks/<int:pk>/drafts | tasks.api.AnnotationDraftListAPI | GET POST
^api/tasks/<int:pk>/annotations/<int:annotation_id>/drafts | tasks.api.AnnotationDraftListAPI | GET POST
^api/tasks/<int:pk>/agreement/ | tasks.api.TaskAgreementAPI | GET
^api/tasks/<int:pk>/summary/ | tasks.api.TaskSummaryAPI | GET
^api/annotations/<int:pk>/ | tasks.api.AnnotationAPI | GET PATCH PUT DELETE
^api/annotations/<int:pk>/convert-to-draft | tasks.api.AnnotationConvertAPI | POST
^api/drafts/<int:pk>/ | tasks.api.AnnotationDraftAPI | GET PATCH PUT DELETE
^api/predictions/$ | tasks.api.PredictionAPI | GET POST
^api/predictions\.(?P<format>[a-z0-9]+)/?$ | tasks.api.PredictionAPI | GET POST
^api/predictions/(?P<pk>[^/.]+)/$ | tasks.api.PredictionAPI | GET PATCH PUT DELETE
^api/predictions/(?P<pk>[^/.]+)\.(?P<format>[a-z0-9]+)/?$ | tasks.api.PredictionAPI | GET PATCH PUT DELETE

# Protected media
^data/upload/<path:filename> | data_import.api.UploadedFileResponse | GET
^storage-data/uploaded/ | data_import.api.DownloadStorageData | GET
^tasks/<int:task_id>/resolve/ | io_storages.proxy_api.TaskResolveStorageUri | GET
^projects/<int:project_id>/resolve/ | io_storages.proxy_api.ProjectResolveStorageUri | GET
^tasks/<int:task_id>/presign/ | io_storages.proxy_api.TaskResolveStorageUri | GET
^projects/<int:project_id>/presign/ | io_storages.proxy_api.ProjectResolveStorageUri | GET
^api/react-code/token/ | io_storages.react_code_proxy.ReactCodeTokenView | POST
^api/react-code/resolve/<str:token>/ | io_storages.react_code_proxy.ReactCodeResolveView | GET OPTIONS
^data/local-files/ | io_storages.localfiles.views.WrappedAPIView | GET

# ML, organizations, and webhooks
^api/organizations/ | organizations.api.OrganizationListAPI | GET POST
^api/organizations/<int:pk> | organizations.api.OrganizationAPI | GET PATCH PUT
^api/organizations/<int:pk>/memberships | organizations.api.OrganizationMemberListAPI | GET
^api/organizations/<int:pk>/memberships/<int:user_pk>/ | organizations.api.OrganizationMemberDetailAPI | GET DELETE
^api/invite | organizations.api.OrganizationInviteAPI | GET
^api/invite/reset-token | organizations.api.OrganizationResetTokenAPI | POST
^api/ml/ | ml.api.MLBackendListAPI | GET POST
^api/ml/<int:pk> | ml.api.MLBackendDetailAPI | GET PUT PATCH DELETE
^api/ml/<int:pk>/train | ml.api.MLBackendTrainAPI | POST
^api/ml/<int:pk>/predict/test | ml.api.MLBackendPredictTestAPI | POST
^api/ml/<int:pk>/interactive-annotating | ml.api.MLBackendInteractiveAnnotating | POST
^api/ml/<int:pk>/versions | ml.api.MLBackendVersionsAPI | GET
^api/webhooks/ | webhooks.api.WebhookListAPI | GET POST
^api/webhooks/<int:pk>/ | webhooks.api.WebhookAPI | GET PATCH PUT DELETE
^api/webhooks/info/ | webhooks.api.WebhookInfoAPI | GET

# Storage management
^api/storages/ | io_storages.all_api.AllImportStorageListAPI | GET
^api/storages/export | io_storages.all_api.AllExportStorageListAPI | GET
^api/storages/types | io_storages.all_api.AllImportStorageTypesAPI | GET
^api/storages/export/types | io_storages.all_api.AllExportStorageTypesAPI | GET
^api/storages/s3/ | io_storages.s3.api.S3ImportStorageListAPI | GET POST
^api/storages/s3/<int:pk> | io_storages.s3.api.S3ImportStorageDetailAPI | GET PATCH PUT DELETE
^api/storages/s3/<int:pk>/sync | io_storages.s3.api.S3ImportStorageSyncAPI | POST
^api/storages/s3/validate | io_storages.s3.api.S3ImportStorageValidateAPI | POST
^api/storages/s3/form | io_storages.s3.api.S3ImportStorageFormLayoutAPI | GET
^api/storages/s3/files | io_storages.api.ImportStorageListFilesAPI | POST
^api/storages/export/s3 | io_storages.s3.api.S3ExportStorageListAPI | GET POST
^api/storages/export/s3/<int:pk> | io_storages.s3.api.S3ExportStorageDetailAPI | GET PATCH PUT DELETE
^api/storages/export/s3/<int:pk>/sync | io_storages.s3.api.S3ExportStorageSyncAPI | POST
^api/storages/export/s3/validate | io_storages.s3.api.S3ExportStorageValidateAPI | POST
^api/storages/export/s3/form | io_storages.s3.api.S3ExportStorageFormLayoutAPI | GET
^api/storages/azure/ | io_storages.azure_blob.api.AzureBlobImportStorageListAPI | GET POST
^api/storages/azure/<int:pk> | io_storages.azure_blob.api.AzureBlobImportStorageDetailAPI | GET PATCH PUT DELETE
^api/storages/azure/<int:pk>/sync | io_storages.azure_blob.api.AzureBlobImportStorageSyncAPI | POST
^api/storages/azure/validate | io_storages.azure_blob.api.AzureBlobImportStorageValidateAPI | POST
^api/storages/azure/form | io_storages.azure_blob.api.AzureBlobImportStorageFormLayoutAPI | GET
^api/storages/azure/files | io_storages.api.ImportStorageListFilesAPI | POST
^api/storages/export/azure | io_storages.azure_blob.api.AzureBlobExportStorageListAPI | GET POST
^api/storages/export/azure/<int:pk> | io_storages.azure_blob.api.AzureBlobExportStorageDetailAPI | GET PATCH PUT DELETE
^api/storages/export/azure/<int:pk>/sync | io_storages.azure_blob.api.AzureBlobExportStorageSyncAPI | POST
^api/storages/export/azure/validate | io_storages.azure_blob.api.AzureBlobExportStorageValidateAPI | POST
^api/storages/export/azure/form | io_storages.azure_blob.api.AzureBlobExportStorageFormLayoutAPI | GET
^api/storages/gcs/ | io_storages.gcs.api.GCSImportStorageListAPI | GET POST
^api/storages/gcs/<int:pk> | io_storages.gcs.api.GCSImportStorageDetailAPI | GET PATCH PUT DELETE
^api/storages/gcs/<int:pk>/sync | io_storages.gcs.api.GCSImportStorageSyncAPI | POST
^api/storages/gcs/validate | io_storages.gcs.api.GCSImportStorageValidateAPI | POST
^api/storages/gcs/form | io_storages.gcs.api.GCSImportStorageFormLayoutAPI | GET
^api/storages/gcs/files | io_storages.api.ImportStorageListFilesAPI | POST
^api/storages/export/gcs | io_storages.gcs.api.GCSExportStorageListAPI | GET POST
^api/storages/export/gcs/<int:pk> | io_storages.gcs.api.GCSExportStorageDetailAPI | GET PATCH PUT DELETE
^api/storages/export/gcs/<int:pk>/sync | io_storages.gcs.api.GCSExportStorageSyncAPI | POST
^api/storages/export/gcs/validate | io_storages.gcs.api.GCSExportStorageValidateAPI | POST
^api/storages/export/gcs/form | io_storages.gcs.api.GCSExportStorageFormLayoutAPI | GET
^api/storages/redis/ | io_storages.redis.api.RedisImportStorageListAPI | GET POST
^api/storages/redis/<int:pk> | io_storages.redis.api.RedisImportStorageDetailAPI | GET PATCH PUT DELETE
^api/storages/redis/<int:pk>/sync | io_storages.redis.api.RedisImportStorageSyncAPI | POST
^api/storages/redis/validate | io_storages.redis.api.RedisImportStorageValidateAPI | POST
^api/storages/redis/form | io_storages.redis.api.RedisImportStorageFormLayoutAPI | GET
^api/storages/export/redis | io_storages.redis.api.RedisExportStorageListAPI | GET POST
^api/storages/export/redis/<int:pk> | io_storages.redis.api.RedisExportStorageDetailAPI | GET PATCH PUT DELETE
^api/storages/export/redis/<int:pk>/sync | io_storages.redis.api.RedisExportStorageSyncAPI | POST
^api/storages/export/redis/validate | io_storages.redis.api.RedisExportStorageValidateAPI | POST
^api/storages/export/redis/form | io_storages.redis.api.RedisExportStorageFormLayoutAPI | GET
^api/storages/localfiles/ | io_storages.localfiles.api.LocalFilesImportStorageListAPI | GET POST
^api/storages/localfiles/<int:pk> | io_storages.localfiles.api.LocalFilesImportStorageDetailAPI | GET PATCH PUT DELETE
^api/storages/localfiles/<int:pk>/sync | io_storages.localfiles.api.LocalFilesImportStorageSyncAPI | POST
^api/storages/localfiles/validate | io_storages.localfiles.api.LocalFilesImportStorageValidateAPI | POST
^api/storages/localfiles/form | io_storages.localfiles.api.LocalFilesImportStorageFormLayoutAPI | GET
^api/storages/localfiles/files | io_storages.api.ImportStorageListFilesAPI | POST
^api/storages/export/localfiles | io_storages.localfiles.api.LocalFilesExportStorageListAPI | GET POST
^api/storages/export/localfiles/<int:pk> | io_storages.localfiles.api.LocalFilesExportStorageDetailAPI | GET PATCH PUT DELETE
^api/storages/export/localfiles/<int:pk>/sync | io_storages.localfiles.api.LocalFilesExportStorageSyncAPI | POST
^api/storages/export/localfiles/validate | io_storages.localfiles.api.LocalFilesExportStorageValidateAPI | POST
^api/storages/export/localfiles/form | io_storages.localfiles.api.LocalFilesExportStorageFormLayoutAPI | GET
"""


def _build_registry():
    registry = {}
    for line in _ROUTES.splitlines():
        if not line or line.startswith('#'):
            continue
        route, handler, methods = line.split(' | ')
        key = (route, handler)
        if key in registry:
            raise ValueError(f'Duplicate B1 route: {route}')
        registry[key] = (frozenset(methods.removesuffix('!').split()), methods.endswith('!'))
    return registry


_ROUTE_METHODS = _build_registry()

# These legacy unanchored regexes resolve on a prefix match. Opt in only the
# canonical operational and sample URLs.
_LITERAL_PATHS = {
    'health/': '/health/',
    'metrics/': '/metrics/',
    # The first version regex resolves both paths. The HTML variant can show settings.
    'version/': '/api/version/',
    'samples/time-series.csv': '/samples/time-series.csv',
    'samples/paragraphs.json': '/samples/paragraphs.json',
}


def _handler_name(callback):
    handler = getattr(callback, 'cls', getattr(callback, 'view_class', callback))
    name = getattr(handler, '__qualname__', '')
    if name == 'enforce_csrf_checks.<locals>.wrapper':
        from users import views

        # The legacy CSRF decorator does not preserve function metadata.
        if handler is views.user_login:
            return 'users.views.user_login'
        if handler is views.user_signup:
            return 'users.views.user_signup'
    return f'{getattr(handler, "__module__", "")}.{name}'


class RouteGateMiddleware(MiddlewareMixin):
    def process_view(self, request, view_func, view_args, view_kwargs):
        if not getattr(settings, 'MZS_ACCESS_ENFORCED', False):
            return None

        route = request.resolver_match.route
        method = 'GET' if request.method == 'HEAD' else request.method
        methods, exclude_embed = _ROUTE_METHODS.get((route, _handler_name(view_func)), ((), False))
        if (
            method in methods
            and request.path_info == _LITERAL_PATHS.get(route, request.path_info)
            and (not exclude_embed or getattr(request, 'embed_project_id', None) is None)
        ):
            return None
        return JsonResponse({'detail': 'This route or method is not permitted.'}, status=403)
