import json
from html import unescape

import pytest
from django import forms
from django.template.loader import render_to_string
from django.urls import reverse


@pytest.fixture(autouse=True)
def auth_assets(settings, tmp_path):
    settings.FRONTEND_HMR = False
    settings.FRONTEND_HOSTNAME = 'https://frontend.example'
    settings.REACT_APP_ROOT = tmp_path / 'vite'
    settings.STATIC_ROOT = tmp_path / 'collected'
    manifest = settings.REACT_APP_ROOT / 'static/js/manifest.json'
    manifest.parent.mkdir(parents=True)
    return manifest


@pytest.mark.parametrize(
    ('template', 'route', 'context', 'fields', 'query'),
    [
        (
            'user_login',
            'user-login',
            {'next': '/somewhere%3Fa%3D1'},
            ['email', 'password', 'persist_session'],
            '?next=/somewhere%3Fa%3D1',
        ),
        (
            'user_signup',
            'user-signup',
            {'next': '/somewhere', 'token': 'invite'},
            ['email', 'password', 'how_find_us', 'elaborate'],
            '?next=/somewhere&token=invite',
        ),
        ('password_reset', 'password_reset', {'unavailable': True}, ['email'], ''),
    ],
)
def test_auth_entry_keeps_native_form(template, route, context, fields, query, rf, auth_assets):
    auth_assets.write_text(json.dumps({'mzs-auth.js': '/react-app/mzs-auth-test.js'}), encoding='utf-8')
    page = render_to_string(f'users/new-ui/{template}.html', context, request=rf.get('/'))
    assert 'src="https://frontend.example/react-app/mzs-auth-test.js"' in page
    assert 'data-mzs-auth' in page
    assert f'action="{reverse(route)}{query}"' in unescape(page)
    assert 'method="post"' in page
    assert 'name="csrfmiddlewaretoken"' in page
    for field in fields:
        assert f'name="{field}"' in page
    if template == 'password_reset':
        assert 'role="alert"' in page


def test_bound_email_and_server_error_render_with_auth_entry(rf, auth_assets):
    auth_assets.write_text(json.dumps({'mzs-auth.js': '/react-app/mzs-auth-test.js'}), encoding='utf-8')

    class LoginForm(forms.Form):
        email = forms.EmailField()

        def clean(self):
            raise forms.ValidationError('Server rejected these credentials.')

    form = LoginForm({'email': 'tester@example.com'})
    page = render_to_string('users/new-ui/user_login.html', {'form': form}, request=rf.get('/'))
    assert 'src="https://frontend.example/react-app/mzs-auth-test.js"' in page
    assert 'value="tester@example.com"' in page
    assert 'Server rejected these credentials.' in page


def test_auth_fallback_without_manifest_entry(rf):
    page = render_to_string('users/new-ui/user_login.html', request=rf.get('/'))
    assert 'mzs-auth.js' not in page
    assert 'name="email"' in page
    assert 'type="submit"' in page


@pytest.mark.parametrize('template', ['users/new-ui/user_login.html', 'users/user_login.html'])
@pytest.mark.parametrize(
    ('locale', 'prompt', 'action'),
    [('zh-CN', '还没有账号？', '注册'), ('en-US', "Don't have an account?", 'Sign up')],
)
def test_login_card_offers_signup_and_one_native_remember_control(template, locale, prompt, action, rf, settings):
    settings.DISABLE_SIGNUP_WITHOUT_LINK = False
    request = rf.get('/user/login/?next=/projects')
    request.COOKIES['mzs_locale'] = locale
    page = render_to_string(template, request=request)
    card = page.split('<div class="form-wrapper">', 1)[1]
    assert card.count('name="persist_session"') == 1
    assert 'class="auth-remember"' in card
    assert 'for="persist_session"' in card
    assert f'<a href="/user/signup/?next=%2Fprojects">{action}</a>' in card
    assert prompt in unescape(card)


@pytest.mark.parametrize('template', ['users/new-ui/user_login.html', 'users/user_login.html'])
def test_invite_only_login_does_not_advertise_public_signup(template, rf, settings):
    settings.DISABLE_SIGNUP_WITHOUT_LINK = True
    page = render_to_string(template, request=rf.get('/user/login/'))
    assert 'href="/user/signup/' not in page


def test_reset_receipt_does_not_load_auth_entry(rf, auth_assets):
    auth_assets.write_text(json.dumps({'mzs-auth.js': '/react-app/mzs-auth-test.js'}), encoding='utf-8')
    page = render_to_string('users/new-ui/password_reset.html', {'done': True}, request=rf.get('/'))
    assert 'mzs-auth-test.js' not in page
    assert 'role="status"' in page


def test_auth_hmr_uses_vite_entry_and_refresh_preamble(rf, settings):
    settings.FRONTEND_HMR = True
    page = render_to_string('users/new-ui/user_login.html', request=rf.get('/'))
    assert '/react-app/@react-refresh' in page
    assert '/react-app/@vite/client' in page
    assert 'src="https://frontend.example/react-app/auth/mzs-auth.tsx"' in page
