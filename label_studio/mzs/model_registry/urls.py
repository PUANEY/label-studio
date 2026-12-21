"""B4 model registry URL patterns. Included from ``mzs.urls`` under ``/api/mzs/v1``."""

from django.urls import re_path

from .api import (
    ModelCheckDetail,
    ModelChecks,
    ModelCompatibility,
    ModelDetail,
    ModelList,
    ProjectModelBindingView,
    ProjectPrelabelPolicyView,
)

urlpatterns = [
    re_path(r'^models/?$', ModelList.as_view(), name='model-list'),
    re_path(r'^models/(?P<pk>[0-9]{1,19})/?$', ModelDetail.as_view(), name='model-detail'),
    re_path(r'^models/(?P<pk>[0-9]{1,19})/checks/?$', ModelChecks.as_view(), name='model-checks'),
    re_path(
        r'^models/(?P<pk>[0-9]{1,19})/checks/(?P<check_id>[0-9a-fA-F-]{36})/?$',
        ModelCheckDetail.as_view(),
        name='model-check-detail',
    ),
    re_path(
        r'^models/(?P<pk>[0-9]{1,19})/compatibility/?$',
        ModelCompatibility.as_view(),
        name='model-compatibility',
    ),
    re_path(
        r'^projects/(?P<pk>[0-9]{1,19})/model-binding/?$',
        ProjectModelBindingView.as_view(),
        name='project-model-binding',
    ),
    re_path(
        r'^projects/(?P<pk>[0-9]{1,19})/prelabel-policy/?$',
        ProjectPrelabelPolicyView.as_view(),
        name='project-prelabel-policy',
    ),
]
