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
        ('GET', '/projects', True),
        ('GET', '/projects/create', True),
        ('GET', '/projects/123/data/456', True),
        ('GET', '/models', True),
        ('GET', '/models/', True),
        ('GET', '/deliveries', True),
        ('GET', '/system', True),
        ('GET', '/system/users', True),
        ('GET', '/system/roles', True),
        ('GET', '/system/menus', True),
        ('GET', '/user/account', True),
        ('POST', '/user/account', False),
        ('POST', '/deliveries', False),
        ('GET', '/api/label_links/', True),
        ('GET', '/api/label_links.json', True),
        ('POST', '/api/label_links/', False),
        ('GET', '/api/label_links/123/', False),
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
        ('GET', '/projects', True),
        ('GET', '/projects/', True),
        ('GET', '/projects/create', True),
        ('GET', '/projects/create/', True),
        ('POST', '/projects/create', False),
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
        ('GET', '/api/jwt/settings', True),
        ('POST', '/api/jwt/settings', False),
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
    if route.startswith('^(?:projects(?:/create)?|'):
        return 'deliveries'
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
        ('GET', '/api/jwt/settings'),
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
@pytest.mark.parametrize(('role', 'delivery_status'), [('admin', 200), ('annotator', 403), (None, 403)])
def test_spa_refresh_and_role_scoped_apis(client, settings, django_user_model, role, delivery_status):
    from mzs.access.models import MemberAccess, Role
    from mzs.access.services import seed_organization
    from organizations.models import Organization, OrganizationMember

    settings.MZS_ACCESS_ENFORCED = True
    organization = Organization.objects.create(title='Route gate')
    user = django_user_model.objects.create_user(
        email='route-gate@example.test', password='route-gate-test-password', active_organization=organization
    )
    member = OrganizationMember.objects.create(organization=organization, user=user)
    seed_organization(organization.pk)
    if role:
        access, _ = MemberAccess.objects.get_or_create(member=member)
        access.roles.add(Role.objects.get(organization=organization, key=role))
    assert client.get('/deliveries').status_code == 302
    login = client.post('/user/login/', {'email': user.email, 'password': 'route-gate-test-password'})
    assert login.status_code == 302
    for path in ('/deliveries', '/system/roles', '/projects/create'):
        for _ in range(2):
            response = client.get(path)
            assert response.status_code == 200, (path, response.status_code, response.get('Location'))
            assert response['Content-Type'].startswith('text/html')
    assert client.get('/api/mzs/v1/deliveries').status_code == delivery_status
    assert client.get('/api/label_links/').status_code == (200 if role else 403)
    assert client.get('/api/labels/').status_code == 403
    assert client.post('/api/label_links/').status_code == 403


@pytest.mark.django_db
@pytest.mark.parametrize(
    ('section', 'account_api', 'role', 'api_status'),
    [
        ('personal-info', '/api/current-user/whoami', 'annotator', 200),
        ('hotkeys', '/api/current-user/hotkeys/', 'annotator', 200),
        ('email-preferences', None, 'annotator', None),
        ('membership-info', '/api/organizations/{org}/memberships/{user}/', 'admin', 200),
        ('membership-info', '/api/organizations/{org}/memberships/{user}/', 'annotator', 403),
        ('personal-access-token', '/api/token/', 'annotator', 200),
    ],
)
def test_account_deep_link_and_read_dependencies(
    client, settings, django_user_model, section, account_api, role, api_status
):
    from mzs.access.models import MemberAccess, Role
    from mzs.access.services import seed_organization
    from organizations.models import Organization, OrganizationMember

    settings.MZS_ACCESS_ENFORCED = True
    organization = Organization.objects.create(title='Account route gate')
    user = django_user_model.objects.create_user(
        email='account@example.test', password='account-test-password', active_organization=organization
    )
    member = OrganizationMember.objects.create(organization=organization, user=user)
    seed_organization(organization.pk)
    access, _ = MemberAccess.objects.get_or_create(member=member)
    access.roles.add(Role.objects.get(organization=organization, key=role))

    path = f'/user/account/{section}'
    anonymous = client.get(path)
    assert anonymous.status_code == 302
    assert anonymous.url.startswith('/user/login/')
    assert client.get('/api/jwt/settings').status_code == 401
    login = client.post('/user/login/', {'email': user.email, 'password': 'account-test-password'})
    assert login.status_code == 302

    response = client.get(path)
    assert response.status_code == 200
    assert response['Content-Type'].startswith('text/html')
    if account_api:
        response = client.get(account_api.format(org=organization.pk, user=user.pk))
        assert response.status_code == api_status
    response = client.get('/api/jwt/settings')
    assert response.status_code == 200
    assert response.json()['api_tokens_enabled'] is True
    response = client.post('/api/jwt/settings', {'api_tokens_enabled': False})
    assert response.status_code == 403
    assert response.json()['detail'] == 'This route or method is not permitted.'
    assert organization.jwt.api_tokens_enabled is True


@pytest.mark.django_db
def test_gate_flag_and_health(client, settings):
    settings.MZS_ACCESS_ENFORCED = True
    assert client.get('/health/').status_code == 200
    assert client.get('/api/').status_code == 403
    assert client.get('/no-such-route/').status_code == 404
    settings.MZS_ACCESS_ENFORCED = False
    assert client.get('/api/').status_code != 403
