import time

import pytest
from django.conf import settings
from django.urls import NoReverseMatch, reverse
from organizations.tests.factories import OrganizationFactory


SPA_PATHS = [
    '/projects/create',
    '/deliveries',
    '/system',
    '/system/users',
    '/system/roles',
    '/system/menus',
    '/projects/1/data/1',
    '/password-reset',
    '/tasks',
    '/models',
    '/user/account/profile',
]


def login_with_active_org(client, django_user_model, email):
    user = django_user_model.objects.create_user(email, password='password')
    org = OrganizationFactory(created_by=user)
    user.active_organization = org
    user.save(update_fields=['active_organization'])
    client.force_login(user)
    session = client.session
    session['last_login'] = time.time()
    session['organization_pk'] = org.pk
    session.save()
    client.cookies[settings.SESSION_COOKIE_NAME] = session.session_key


@pytest.mark.django_db
def test_authenticated_history_mode_routes_render_the_spa_shell(client, django_user_model):
    login_with_active_org(client, django_user_model, 'spa@example.com')
    for path in SPA_PATHS:
        response = client.get(path, HTTP_ACCEPT='text/html')
        assert response.status_code == 200, (path, response.content[:200])
        assert b'<html' in response.content.lower(), path


@pytest.mark.django_db
def test_unknown_api_and_non_spa_routes_remain_404(client, django_user_model):
    login_with_active_org(client, django_user_model, 'spa-404@example.com')
    assert client.get('/api/mzs/v1/not-a-route').status_code == 404
    assert client.get('/not-a-frontend-route').status_code == 404


@pytest.mark.django_db
@pytest.mark.parametrize('path', ['/api-auth/login/', '/api-auth/logout/'])
@pytest.mark.parametrize('method', ['get', 'post'])
def test_drf_browsable_api_auth_routes_are_not_mounted(client, path, method):
    """Sign-in goes through the app's own login views only; DRF's login and logout pages are not served."""
    response = getattr(client, method)(path, {'username': 'user@example.org', 'password': 'not-a-password'})
    assert response.status_code == 404


@pytest.mark.parametrize('name', ['rest_framework:login', 'rest_framework:logout'])
def test_drf_browsable_api_auth_url_names_are_not_registered(name):
    with pytest.raises(NoReverseMatch):
        reverse(name)
