import re
import time

import pytest
from django.conf import settings
from django.core import mail
from django.test import Client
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
def test_guest_password_reset_form(client):
    for path in ('/password-reset/', '/password-reset'):
        response = client.get(path)
        assert response.status_code == 200
        assert '找回密码' in response.content.decode()
        assert b'name="email"' in response.content
    assert b'/password-reset/' in client.get('/user/login/').content
    client.cookies['mzs_locale'] = 'en-US'
    assert b'Reset password' in client.get('/password-reset/').content
    assert Client(enforce_csrf_checks=True).post('/password-reset/', {'email': 'u@example.com'}).status_code == 403


@pytest.mark.django_db
def test_reset_does_not_claim_to_send_without_mail_configuration(client, settings):
    settings.HOSTNAME = 'https://labels.example.com'
    settings.EMAIL_BACKEND = 'django.core.mail.backends.dummy.EmailBackend'
    client.get('/password-reset/')
    response = client.post(
        '/password-reset/',
        {'email': 'u@example.com', 'csrfmiddlewaretoken': client.cookies[settings.CSRF_COOKIE_NAME].value},
    )
    assert '暂时无法发送重置邮件' in response.content.decode()


@pytest.mark.django_db
def test_password_reset_mail_and_generic_receipt(django_user_model, settings):
    settings.MZS_ACCESS_ENFORCED = True
    client = Client(enforce_csrf_checks=True)
    settings.HOSTNAME = 'https://labels.example.com'
    settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
    user = django_user_model.objects.create_user('member@example.com', password='password')
    inactive = django_user_model.objects.create_user('inactive@example.com', password='password')
    inactive.is_active = False
    inactive.save(update_fields=['is_active'])
    invited = django_user_model.objects.create_user('invite@example.com', password=None)
    for path in ('/password-reset/', '/password-reset'):
        assert client.get(path).status_code == 200
    assert client.post('/password-reset/', {'email': user.email}).status_code == 403
    assert client.get('/admin/').status_code == 403
    assert client.get('/api/mzs/v1/projects').status_code == 401
    for email in (user.email, inactive.email, invited.email, 'unknown@example.com'):
        response = client.post(
            '/password-reset/', {'email': email, 'csrfmiddlewaretoken': client.cookies[settings.CSRF_COOKIE_NAME].value}
        )
        assert response.status_code == 302 and response.url == '/password-reset/done/'
    assert '查收邮件' in client.get(response.url).content.decode()
    assert len(mail.outbox) == 1
    assert mail.outbox[0].to == [user.email]
    path = re.search(r'https://labels\.example\.com(/user/reset/[^/]+/[^/]+/)', mail.outbox[0].body).group(1)
    confirm = client.get(path, follow=True)
    assert b'name="new_password1"' in confirm.content
    assert b'name="new_password2"' in confirm.content
    confirm_path = confirm.redirect_chain[-1][0]
    new_password = 'Fresh-local-password-123!'
    form = {'new_password1': new_password, 'new_password2': new_password}
    assert client.post(confirm_path, form).status_code == 403
    form['csrfmiddlewaretoken'] = client.cookies[settings.CSRF_COOKIE_NAME].value
    completed = client.post(confirm_path, form, follow=True)
    assert completed.redirect_chain == [(reverse('user-login'), 302)]
    assert completed.status_code == 200
    user.refresh_from_db()
    assert user.check_password(new_password)
    assert client.get('/admin/').status_code == 403
    assert client.get('/api/mzs/v1/projects').status_code == 401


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
