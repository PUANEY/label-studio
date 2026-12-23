from types import SimpleNamespace

from django.template.loader import render_to_string
from django.test import Client, SimpleTestCase, TestCase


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
