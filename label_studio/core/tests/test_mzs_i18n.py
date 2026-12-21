"""定开 i18n 的服务端测试：登录错误按稳定 code 渲染、批量操作标题按 action id 翻译。"""

from django import forms
from django.template import Context, Template
from django.test import SimpleTestCase

from core.mzs_i18n import normalize_locale, translate_dm_action_title

ERRORS_TEMPLATE = '{% load mzs_i18n %}{% mzs_form_errors form as errors %}{% for error in errors %}{{ error }}{% endfor %}'


class CodedLoginForm(forms.Form):
    email = forms.EmailField()
    password = forms.CharField()

    def clean(self):
        raise forms.ValidationError('This account has been disabled.', code='account_disabled')


class InvalidCredentialsForm(CodedLoginForm):
    def clean(self):
        raise forms.ValidationError("The email and password you entered don't match.", code='invalid_credentials')


class PlainErrorForm(forms.Form):
    email = forms.EmailField()

    def clean(self):
        raise forms.ValidationError('Email is too long')


def render_errors(form, locale):
    return Template(ERRORS_TEMPLATE).render(Context({'form': form, 'mzs_locale': locale}))


class MzsFormErrorTests(SimpleTestCase):
    def _bound(self, form_class):
        form = form_class(data={'email': 'a@b.c', 'password': 'x'})
        form.is_valid()
        return form

    def test_renders_account_disabled_by_code(self):
        form = self._bound(CodedLoginForm)
        self.assertEqual(render_errors(form, 'zh-CN'), '该账号已被停用。')
        self.assertEqual(render_errors(form, 'en-US'), 'This account has been disabled.')

    def test_renders_invalid_credentials_by_code(self):
        form = self._bound(InvalidCredentialsForm)
        self.assertEqual(render_errors(form, 'zh-CN'), '输入的邮箱和密码不匹配。')
        self.assertEqual(render_errors(form, 'en-US'), "The email and password you entered don&#x27;t match.")

    def test_keeps_server_message_without_code(self):
        form = PlainErrorForm(data={'email': 'a@b.c'})
        form.is_valid()
        self.assertEqual(render_errors(form, 'zh-CN'), 'Email is too long')


class MzsDmActionTitleTests(SimpleTestCase):
    def test_translates_known_actions(self):
        self.assertEqual(translate_dm_action_title('delete_tasks', 'zh-CN'), '删除任务')
        self.assertEqual(translate_dm_action_title('delete_tasks', 'en-US'), 'Delete Tasks')
        self.assertEqual(translate_dm_action_title('next_task', 'zh-CN'), '生成下一条任务')

    def test_returns_none_for_unregistered_action(self):
        self.assertIsNone(translate_dm_action_title('add_data_field', 'zh-CN'))
        self.assertIsNone(translate_dm_action_title(None, 'zh-CN'))

    def test_locale_falls_back_to_zh_cn(self):
        self.assertEqual(normalize_locale('fr'), 'zh-CN')
        self.assertEqual(normalize_locale(None), 'zh-CN')
        self.assertEqual(normalize_locale('en-US'), 'en-US')
