"""定开模板标签：`{% mzs_t 'login.password' %}`。

locale 来自 context_processors 注入的 `mzs_locale`（cookie `mzs_locale`，默认 zh-CN）。
不启用 Django 全站 USE_I18N。
"""

from __future__ import annotations

from django import template

from core.mzs_i18n import DEFAULT_LOCALE, translate

register = template.Library()


@register.simple_tag(takes_context=True)
def mzs_t(context, key: str, **kwargs):
    """按 key 输出当前 locale 的文案，支持 `{name}` 形式的变量插值。"""
    locale = context.get('mzs_locale') or DEFAULT_LOCALE
    return translate(key, locale, **kwargs)
