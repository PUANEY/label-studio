from types import SimpleNamespace

from django.core.exceptions import PermissionDenied
from django.template.loader import render_to_string
from django.test import Client, SimpleTestCase, TestCase, override_settings
from django.urls import path


def _raise_server_error(request):
    raise RuntimeError('AC-01-08 isolated server error')


def _forbidden_response(request):
    raise PermissionDenied('AC-01-08 isolated permission denial')


ERROR_RESPONSE_URLS = [
    path('forbidden/', _forbidden_response),
    path('server-error/', _raise_server_error),
]
urlpatterns = ERROR_RESPONSE_URLS


class GlobalErrorTemplateTests(SimpleTestCase):
    def test_error_pages_keep_brand_chinese_copy_and_navigation(self):
        expected = {
            '404.html': ('404 | 迈智数', '页面不存在'),
            '403.html': ('403 | 迈智数', '抱歉，没有权限执行此操作。'),
            '500.html': ('500 | 迈智数', '抱歉，出了点问题。'),
        }

        for template, (title, message) in expected.items():
            with self.subTest(status=template[:3]):
                html = render_to_string(template, {'settings': SimpleNamespace(HOSTNAME='')})
                self.assertIn(title, html)
                self.assertIn(message, html)
                self.assertIn('返回上一页', html)
                self.assertIn('回到首页', html)
                self.assertNotIn('Label Studio', html)
                self.assertNotIn('heidi', html.lower())


class GlobalNotFoundResponseTests(TestCase):
    def test_unknown_url_returns_retryable_404(self):
        response = Client().get('/ac-01-08-this-route-does-not-exist/')

        self.assertEqual(response.status_code, 404)
        self.assertContains(response, '404 | 迈智数', status_code=404)
        self.assertContains(response, '项目或页面加载失败', status_code=404)
        self.assertContains(response, '重试', status_code=404)
        self.assertContains(response, '返回上一页', status_code=404)
        self.assertContains(response, '回到首页', status_code=404)

    @override_settings(ROOT_URLCONF=__name__, DEBUG=False)
    def test_forbidden_and_server_error_routes_return_branded_http_errors(self):
        client = Client(raise_request_exception=False)

        forbidden = client.get('/forbidden/')
        self.assertEqual(forbidden.status_code, 403)
        self.assertContains(forbidden, '403 | 迈智数', status_code=403)
        self.assertContains(forbidden, '抱歉，没有权限执行此操作。', status_code=403)
        self.assertContains(forbidden, '返回上一页', status_code=403)
        self.assertContains(forbidden, '回到首页', status_code=403)
        self.assertNotIn(b'Label Studio', forbidden.content)
        self.assertNotIn(b'heidi', forbidden.content.lower())

        server_error = client.get('/server-error/')
        self.assertEqual(server_error.status_code, 500)
        self.assertContains(server_error, '500 | 迈智数', status_code=500)
        self.assertContains(server_error, '抱歉，出了点问题。', status_code=500)
        self.assertContains(server_error, '返回上一页', status_code=500)
        self.assertContains(server_error, '回到首页', status_code=500)
        self.assertNotIn(b'Label Studio', server_error.content)
        self.assertNotIn(b'heidi', server_error.content.lower())
