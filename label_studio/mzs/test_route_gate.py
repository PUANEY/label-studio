import re

import pytest
from django.conf import settings
from django.urls import resolve


@pytest.mark.parametrize(
    ('method', 'path', 'allowed'),
    [
        ('GET', '/tasks', True),
        ('GET', '/tasks/', True),
        ('POST', '/tasks', False),
        ('GET', '/health/', True),
        ('POST', '/health/', False),
        ('GET', '/api/version/', True),
        ('GET', '/version/', False),
        ('GET', '/health/unregistered/', False),
        ('GET', '/trigger500/', False),
        ('POST', '/user/login/', True),
        ('GET', '/password-reset/', True),
        ('POST', '/password-reset', True),
        ('GET', '/password-reset/done/', True),
        ('POST', '/password-reset/done/', False),
        ('GET', '/user/reset/example/set-password/', True),
        ('POST', '/user/reset/example/set-password/', True),
        ('DELETE', '/user/reset/example/set-password/', False),
        ('POST', '/api/token/refresh/', True),
        ('GET', '/api/mzs/v1/me/access', True),
        ('GET', '/api/mzs/v1/overview', True),
        ('POST', '/api/mzs/v1/overview', False),
        ('GET', '/api/mzs/v1/projects', True),
        ('POST', '/api/mzs/v1/projects', True),
        ('DELETE', '/api/mzs/v1/projects', False),
        ('GET', '/api/mzs/v1/projects/123', True),
        ('POST', '/api/mzs/v1/projects/123', False),
        ('POST', '/api/mzs/v1/projects/123/workbench/start', True),
        ('POST', '/api/mzs/v1/projects/123/purge-preview', True),
        ('GET', '/api/mzs/v1/projects/123/purge-preview', False),
        ('POST', '/api/mzs/v1/projects/123/purges', True),
        ('GET', '/api/mzs/v1/projects/123/purges', False),
        ('GET', '/api/projects/', True),
        ('HEAD', '/api/projects/', True),
        ('PUT', '/api/projects/', False),
        ('POST', '/api/projects/123/import', True),
        ('GET', '/projects/123/settings/labeling', True),
        ('GET', '/api/dm/views.json', True),
        ('DELETE', '/api/dm/views/reset.json', True),
        ('POST', '/api/dm/views/reset.json', False),
        ('POST', '/api/dm/views/order/', True),
        ('PATCH', '/api/dm/views/order/', False),
        ('DELETE', '/api/predictions/123.json', True),
        ('POST', '/api/storages/s3/123/sync', True),
        ('GET', '/api/storages/s3/123/sync', False),
        ('GET', '/api/storages/export/localfiles/form', True),
        ('GET', '/api/ml/123/versions', True),
        ('HEAD', '/data/upload/123/some-file', True),
        ('HEAD', '/data/local-files/', True),
        ('GET', '/projects/123/presign/', True),
        ('OPTIONS', '/api/react-code/resolve/example/', True),
        ('GET', '/api/users/', True),
        ('GET', '/api/users.json', True),
        ('PATCH', '/api/users/123.json', True),
        ('PUT', '/api/users/123/', False),
        ('POST', '/api/users/123/avatar.json', True),
        ('GET', '/api/users/123/avatar/', False),
        ('GET', '/api/jwt/settings', False),
        ('GET', '/api/labels/', False),
        ('GET', '/data/avatars/some-file', True),
        ('POST', '/api/webhooks/info/', False),
        ('GET', '/api/current-user/product-tour', True),
        ('PATCH', '/api/current-user/product-tour', False),
        ('GET', '/admin/', False),
    ],
)
def test_resolved_route_policy(settings, rf, method, path, allowed):
    from mzs.access.route_gate import RouteGateMiddleware

    settings.MZS_ACCESS_ENFORCED = True
    request = rf.generic(method, path)
    match = request.resolver_match = resolve(path)
    result = RouteGateMiddleware(lambda request: None).process_view(request, match.func, match.args, match.kwargs)
    if allowed:
        assert result is None
    else:
        assert result.status_code == 403


def test_registry_entries_resolve_to_expected_handlers():
    from mzs.access.route_gate import _LITERAL_PATHS, _ROUTE_METHODS, _handler_name

    for route, expected_handler in _ROUTE_METHODS:
        path = _LITERAL_PATHS.get(route, '/' + _representative_path(route))
        match = resolve(path)
        assert (match.route, _handler_name(match.func)) == (route, expected_handler), path


def _representative_path(route):
    path = re.sub(r'\(\?P<format>.*?\)', 'json', route)
    if '/jobs/' in route or '/deliveries/' in route:
        path = re.sub(r'\(\?P<pk>.*?\)', '00000000-0000-0000-0000-000000000001', path)
    path = re.sub(r'\(\?P<check_id>.*?\)', '00000000-0000-0000-0000-000000000001', path)
    # Any other numeric ID group (task_id, member_id, ...) resolves to a representative ID.
    path = re.sub(r'\(\?P<\w+>\[0-9\]\{1,19\}\)', '123', path)
    path = re.sub(r'\(\?P<pk>.*?\)', '123', path)
    path = re.sub(r'\(\?P<kind>.*?\)', 'package', path)
    path = re.sub(r'\(\?P<path>.*?\)', 'example.txt', path)
    path = re.sub(r'<int:\w+>', '123', path)
    path = re.sub(r'<(?:\w+:)?\w+>', 'example', path)
    return path.lstrip('^').rstrip('$').replace('?', '').replace(r'\.', '.')


@pytest.mark.parametrize(
    ('method', 'path'),
    [
        ('POST', '/api/token/rotate/'),
        ('GET', '/password-reset/'),
        ('GET', '/password-reset/done/'),
        ('POST', '/user/reset/example/set-password/'),
        ('GET', '/api/users/'),
        ('POST', '/api/users/123/avatar/'),
        ('GET', '/data/avatars/example.png'),
    ],
)
def test_embed_cannot_enter_self_service_routes(settings, rf, method, path):
    from mzs.access.route_gate import RouteGateMiddleware

    settings.MZS_ACCESS_ENFORCED = True
    request = rf.generic(method, path)
    request.embed_project_id = 123
    match = request.resolver_match = resolve(request.path_info)
    response = RouteGateMiddleware(lambda request: None).process_view(request, match.func, match.args, match.kwargs)
    assert response.status_code == 403


def test_gate_is_installed_after_jwt():
    assert settings.MIDDLEWARE.index('mzs.access.route_gate.RouteGateMiddleware') == (
        settings.MIDDLEWARE.index('jwt_auth.middleware.JWTAuthenticationMiddleware') + 1
    )


@pytest.mark.django_db
def test_gate_flag_and_health(client, settings):
    settings.MZS_ACCESS_ENFORCED = True
    assert client.get('/health/').status_code == 200
    assert client.get('/api/').status_code == 403
    assert client.get('/no-such-route/').status_code == 404
    settings.MZS_ACCESS_ENFORCED = False
    assert client.get('/api/').status_code != 403
