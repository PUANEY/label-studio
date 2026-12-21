"""Prelabel URL patterns (W0 contract). Include from ``mzs.urls`` under ``/api/mzs/v1``.

Route-gate registry lines (``mzs.access.route_gate``), all ``tasks.view`` + ``prelabel.run``:

    api/mzs/v1/projects/(?P<pk>[0-9]{1,19})/prelabels/preview/?$ | mzs.prelabel.api.PrelabelPreview | POST OPTIONS
    api/mzs/v1/projects/(?P<pk>[0-9]{1,19})/prelabels/?$ | mzs.prelabel.api.PrelabelSubmit | POST OPTIONS
    api/mzs/v1/projects/(?P<pk>[0-9]{1,19})/tasks/(?P<task_id>[0-9]{1,19})/prelabels/?$ | mzs.prelabel.api.TaskPrelabel | POST OPTIONS
"""

from django.urls import re_path

from .api import PrelabelPreview, PrelabelSubmit, TaskPrelabel

app_name = 'mzs'

urlpatterns = [
    re_path(r'^projects/(?P<pk>[0-9]{1,19})/prelabels/preview/?$', PrelabelPreview.as_view(), name='prelabel-preview'),
    re_path(r'^projects/(?P<pk>[0-9]{1,19})/prelabels/?$', PrelabelSubmit.as_view(), name='prelabel-submit'),
    re_path(
        r'^projects/(?P<pk>[0-9]{1,19})/tasks/(?P<task_id>[0-9]{1,19})/prelabels/?$',
        TaskPrelabel.as_view(),
        name='prelabel-task',
    ),
]
