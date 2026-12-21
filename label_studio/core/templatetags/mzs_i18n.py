"""定开模板标签：`{% mzs_t 'login.password' %}`。

locale 来自 context_processors 注入的 `mzs_locale`（cookie `mzs_locale`，默认 zh-CN）。
不启用 Django 全站 USE_I18N。
"""

from __future__ import annotations

from django import template

from core.mzs_i18n import DEFAULT_LOCALE, has, translate

register = template.Library()


@register.simple_tag(takes_context=True)
def mzs_t(context, key: str, **kwargs):
    """按 key 输出当前 locale 的文案，支持 `{name}` 形式的变量插值。"""
    locale = context.get('mzs_locale') or DEFAULT_LOCALE
    return translate(key, locale, **kwargs)


@register.simple_tag(takes_context=True)
def mzs_form_errors(context, form, field=None):
    """按稳定 code 渲染表单错误，返回文案列表。

    - 只在错误带 code 且字典里有对应 key 时翻译；否则原样返回服务端文案（不做英文句子匹配）。
    - field 省略时取非字段错误（__all__）。
    """
    locale = context.get('mzs_locale') or DEFAULT_LOCALE
    try:
        data = form.errors.as_data()
    except AttributeError:
        return []

    errors = data.get(field if field is not None else '__all__', [])
    rendered = []
    for error in errors:
        code = getattr(error, 'code', None)
        messages = getattr(error, 'messages', None)
        message = messages[0] if messages else str(error)
        key = f'login.{code}' if code else None
        rendered.append(translate(key, locale) if key and has(key) else message)
    return rendered
