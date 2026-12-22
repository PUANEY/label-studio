import pytest
from django.contrib.staticfiles import finders
from django.core import mail
from django.template.loader import render_to_string
from django.urls import reverse
from organizations.tests.factories import OrganizationFactory
from PIL import Image
from users.models import User


@pytest.fixture
def unhashed_static_urls(settings):
    settings.STORAGES = {
        **settings.STORAGES,
        'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
    }


@pytest.mark.usefixtures('unhashed_static_urls')
@pytest.mark.parametrize('template', ['users/user_signup.html', 'users/new-ui/user_signup.html'])
def test_signup_uses_mzs_brand_without_newsletter_promotion(template, rf):
    page = render_to_string(template, request=rf.get('/user/signup/'))
    assert 'MZS' in page
    assert 'images/mzs-mark.svg' in page
    assert 'allow_newsletters' not in page
    assert 'Human Signal Logo' not in page
    assert 'images/favicon-32.png' in page


@pytest.mark.django_db
@pytest.mark.parametrize('locale', ['en-US', 'zh-CN'])
def test_account_has_no_newsletter_controls_or_profile_logging(rf, locale):
    user = OrganizationFactory().created_by
    request = rf.get('/user/account/')
    request.user = user
    request.COOKIES['mzs_locale'] = locale
    page = render_to_string('users/user_account.html', {'user': user}, request=request)
    assert 'product updates' not in page
    assert '产品动态' not in page
    assert 'allow_newsletters' not in page
    assert 'console.log' not in page
    assert 'name="first_name"' in page
    assert '<title>迈智数</title>' in page
    assert 'page_title: "迈智数"' in page
    assert 'app_name: "迈智数"' in page


@pytest.mark.django_db
@pytest.mark.parametrize('name', ['swagger-ui', 'redoc'])
def test_api_documentation_uses_the_branded_title(client, name):
    response = client.get(reverse(name))
    assert response.status_code == 200
    assert '<title>迈智数 API</title>' in response.content.decode()


@pytest.mark.parametrize(
    ('template', 'zh_title', 'en_title'),
    [
        ('users/user_login.html', '登录', 'Log in'),
        ('users/new-ui/user_login.html', '登录', 'Log in'),
        ('users/user_signup.html', '注册', 'Sign Up'),
        ('users/new-ui/user_signup.html', '注册', 'Sign Up'),
        ('users/new-ui/password_reset.html', '找回密码', 'Reset password'),
        ('users/new-ui/password_reset_confirm.html', '设置新密码', 'Set password'),
    ],
)
@pytest.mark.parametrize('locale', ['zh-CN', 'en-US'])
def test_auth_page_titles_use_the_literal_brand_in_both_locales(template, zh_title, en_title, locale, rf):
    request = rf.get('/')
    request.COOKIES['mzs_locale'] = locale
    page = render_to_string(template, request=request)
    title = zh_title if locale == 'zh-CN' else en_title
    assert page.count('<title>') == 1
    assert f'<title>{title} | 迈智数</title>' in page


@pytest.mark.django_db
@pytest.mark.parametrize(('locale', 'label'), [('zh-CN', '搜索引擎'), ('en-US', 'Search engine')])
def test_referral_labels_keep_the_submitted_value(client, locale, label):
    client.cookies['mzs_locale'] = locale
    page = client.get(reverse('user-signup')).content.decode()
    assert f'<option value="Search engine" >{label}</option>' in page


@pytest.mark.django_db
@pytest.mark.parametrize('locale', ['zh-CN', 'en-US'])
def test_password_reset_email_uses_mzs_brand(client, settings, locale):
    settings.HOSTNAME = 'https://example.test'
    settings.EMAIL_BACKEND = 'django.core.mail.backends.locmem.EmailBackend'
    settings.FROM_EMAIL = 'MZS <mail@example.test>'
    email = 'branding-reset@example.test'
    User.objects.create_user(email=email, password='test-only-password')
    client.cookies['mzs_locale'] = locale
    url = reverse('password_reset')
    client.get(url)
    response = client.post(url, {'email': email, 'csrfmiddlewaretoken': client.cookies[settings.CSRF_COOKIE_NAME].value})
    assert response.status_code == 302
    (message,) = mail.outbox
    assert message.subject == {'zh-CN': '找回密码 · 迈智数', 'en-US': 'Reset password · 迈智数'}[locale]
    assert message.from_email == 'MZS <mail@example.test>'
    assert '迈智数' in message.body
    assert 'MZS' not in message.body
    assert 'https://example.test/user/reset/' in message.body


@pytest.mark.usefixtures('unhashed_static_urls')
@pytest.mark.parametrize('status', [403, 404, 500])
def test_error_page_has_a_single_branded_title_and_artwork(status):
    page = render_to_string(f'{status}.html', {'mzs_locale': 'en-US'})
    assert page.count('<title>') == 1
    assert f'<title>{status} | 迈智数</title>' in page
    assert f'images/mzs-error-{status}.svg' in page


def test_favicon_dimensions():
    with Image.open(finders.find('images/favicon.ico')) as icon:
        assert icon.ico.sizes() == {(16, 16), (32, 32), (180, 180)}
    for size in (16, 32, 180):
        with Image.open(finders.find(f'images/favicon-{size}.png')) as icon:
            assert icon.size == (size, size)
