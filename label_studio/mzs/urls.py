from django.urls import include, re_path

from .access.me_api import MeAccess, MePreferences
from .access.menus_api import MenuDetail, Menus
from .access.roles_api import RolePermissionView, Roles
from .access.users_api import Users
from .delivery.api import DeliveryDetail, DeliveryDownload, DeliveryFormats, DeliveryList
from .jobs.api import DismissTerminal, JobActions, JobDetail, JobList
from .overview.api import Overview
from .project_ops.api import ProjectDetail, ProjectList, PurgePreview, PurgeSubmit, WorkbenchStart

app_name = 'mzs'

urlpatterns = [
    re_path(r'^overview/?$', Overview.as_view(), name='overview'),
    re_path(r'^projects/?$', ProjectList.as_view(), name='project-list'),
    re_path(r'^projects/(?P<pk>[0-9]{1,19})/?$', ProjectDetail.as_view(), name='project-detail'),
    re_path(
        r'^projects/(?P<pk>[0-9]{1,19})/workbench/start/?$',
        WorkbenchStart.as_view(),
        name='project-workbench-start',
    ),
    re_path(
        r'^projects/(?P<pk>[0-9]{1,19})/purge-preview/?$', PurgePreview.as_view(), name='project-purge-preview'
    ),
    re_path(r'^projects/(?P<pk>[0-9]{1,19})/purges/?$', PurgeSubmit.as_view(), name='project-purges'),
    re_path(r'^projects/(?P<pk>[0-9]{1,19})/delivery-formats/?$', DeliveryFormats.as_view(), name='delivery-formats'),
    re_path(r'^deliveries/?$', DeliveryList.as_view(), name='delivery-list'),
    re_path(r'^deliveries/(?P<pk>[0-9a-fA-F-]{36})/?$', DeliveryDetail.as_view(), name='delivery-detail'),
    re_path(
        r'^deliveries/(?P<pk>[0-9a-fA-F-]{36})/files/(?P<kind>[^/]+)/?$',
        DeliveryDownload.as_view(),
        name='delivery-download',
    ),
    re_path(r'^jobs/?$', JobList.as_view(), name='job-list'),
    re_path(r'^jobs/dismiss-terminal/?$', DismissTerminal.as_view(), name='job-dismiss-terminal'),
    re_path(r'^jobs/(?P<pk>[0-9a-fA-F-]{36})/?$', JobDetail.as_view(), name='job-detail'),
    re_path(r'^jobs/(?P<pk>[0-9a-fA-F-]{36})/actions/?$', JobActions.as_view(), name='job-actions'),
    re_path(r'^me/access/?$', MeAccess.as_view(), name='me-access'),
    re_path(r'^me/preferences/?$', MePreferences.as_view(), name='me-preferences'),
    re_path(
        r'^system/users/?$', Users.as_view(http_method_names=['get', 'head', 'post', 'options']), name='system-users'
    ),
    re_path(
        r'^system/users/(?P<pk>[0-9]{1,19})/?$',
        Users.as_view(http_method_names=['get', 'head', 'patch', 'delete', 'options']),
        name='system-user',
    ),
    re_path(
        r'^system/roles/?$', Roles.as_view(http_method_names=['get', 'head', 'post', 'options']), name='system-roles'
    ),
    re_path(
        r'^system/roles/(?P<pk>[0-9]{1,19})/?$',
        Roles.as_view(http_method_names=['get', 'head', 'patch', 'delete', 'options']),
        name='system-role',
    ),
    re_path(
        r'^system/roles/(?P<pk>[0-9]{1,19})/permissions/?$',
        RolePermissionView.as_view(),
        name='system-role-permissions',
    ),
    re_path(r'^system/menus/?$', Menus.as_view(), name='system-menus'),
    re_path(r'^system/menus/(?P<pk>[0-9]{1,19})/?$', MenuDetail.as_view(), name='system-menu'),
    # B4 model registry, checks, compatibility, project binding and prelabel policy.
    re_path(r'^', include('mzs.model_registry.urls')),
    re_path(r'^', include('mzs.prelabel.urls')),
]
