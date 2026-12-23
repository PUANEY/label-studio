"""定开界面的服务端文案（登录/注册与错误页）。

来源：docs/maizhishu/i18n/ui-strings.zh-en.json 的 login / error_pages 模块。
只翻译产品界面；表单校验错误由 users/forms.py 的稳定 code 负责（不在此处匹配英文句子）。
"""

from __future__ import annotations

DEFAULT_LOCALE = 'zh-CN'
SUPPORTED_LOCALES = ('zh-CN', 'en-US')

# key -> {locale: 文案}
STRINGS: dict[str, dict[str, str]] = {
    # 登录 / 注册
    'login.brand_name': {'zh-CN': '迈智数 MZS', 'en-US': 'MZS'},
    'login.brand_tagline': {'zh-CN': '数据标注平台', 'en-US': 'Data annotation platform'},
    'login.forgot': {'zh-CN': '忘记密码？', 'en-US': 'Forgot password?'},
    'login.reset': {'zh-CN': '找回密码', 'en-US': 'Reset password'},
    'login.reset_hint': {
        'zh-CN': '输入注册时使用的邮箱地址，我们会向该邮箱发送密码重置链接。',
        'en-US': 'Enter the email address you signed up with to request a password reset link.',
    },
    'login.send_link': {'zh-CN': '发送重置链接', 'en-US': 'Send reset link'},
    'login.reset_done': {'zh-CN': '请查收邮件', 'en-US': 'Check your email'},
    'login.reset_receipt': {
        'zh-CN': '如果该邮箱对应的账号可以重置密码，你将收到一封包含重置链接的邮件。',
        'en-US': 'If the account is eligible, you will receive an email with a password reset link.',
    },
    'login.reset_unavailable': {
        'zh-CN': '暂时无法发送重置邮件，请联系管理员。',
        'en-US': 'Password reset email is unavailable. Contact your administrator.',
    },
    'login.reset_email': {
        'zh-CN': '请通过以下链接重置你的迈智数账号密码。如果你没有申请重置密码，请忽略此邮件。',
        'en-US': 'Use this link to reset your 迈智数 account password. If you did not request a reset, ignore this email.',
    },
    'login.back_to_login': {'zh-CN': '返回登录', 'en-US': 'Back to login'},
    'login.email_invalid': {'zh-CN': '请输入有效的邮箱地址。', 'en-US': 'Enter a valid email address.'},
    'login.new_password': {'zh-CN': '新密码', 'en-US': 'New password'},
    'login.confirm_password': {'zh-CN': '确认新密码', 'en-US': 'Confirm new password'},
    'login.password_mismatch': {'zh-CN': '两次输入的密码不一致。', 'en-US': 'The passwords do not match.'},
    'login.set_password': {'zh-CN': '设置新密码', 'en-US': 'Set password'},
    'login.invalid_reset': {
        'zh-CN': '密码重置链接无效或已过期。',
        'en-US': 'The password reset link is invalid or has expired.',
    },
    'login.page_title_log_in': {'zh-CN': '登录', 'en-US': 'Log in'},
    'login.email_address': {'zh-CN': '邮箱地址', 'en-US': 'Email Address'},
    'login.email_placeholder_legacy': {'zh-CN': '邮箱', 'en-US': 'Email'},
    'login.password': {'zh-CN': '密码', 'en-US': 'Password'},
    'login.keep_logged_in': {'zh-CN': '在此浏览器中保持登录状态', 'en-US': 'Keep me logged in this browser'},
    'login.log_in_button': {'zh-CN': '登录', 'en-US': 'Log in'},
    'login.no_account_prompt': {'zh-CN': '还没有账号？', 'en-US': "Don't have an account?"},
    'login.sign_up_link': {'zh-CN': '注册', 'en-US': 'Sign up'},
    'login.page_title_sign_up': {'zh-CN': '注册', 'en-US': 'Sign Up'},
    'login.how_did_you_hear': {
        'zh-CN': '你是如何了解到迈智数的？',
        'en-US': 'How did you hear about MZS?',
    },
    'login.referral_Gi': {'zh-CN': 'GitHub', 'en-US': 'GitHub'},
    'login.referral_Em': {'zh-CN': '电子邮件或订阅邮件', 'en-US': 'Email or newsletter'},
    'login.referral_Se': {'zh-CN': '搜索引擎', 'en-US': 'Search engine'},
    'login.referral_Fr': {'zh-CN': '朋友或同事', 'en-US': 'Friend or coworker'},
    'login.referral_Ad': {'zh-CN': '广告', 'en-US': 'Ad'},
    'login.referral_Ot': {'zh-CN': '其他', 'en-US': 'Other'},
    'login.select_an_option': {'zh-CN': '请选择', 'en-US': 'Select an option'},
    'login.please_elaborate': {'zh-CN': '请补充说明', 'en-US': 'Please elaborate'},
    'login.create_account_button': {'zh-CN': '创建账号', 'en-US': 'Create Account'},
    'login.have_account_prompt': {'zh-CN': '已有账号？', 'en-US': 'Already have an account?'},
    'login.log_in_link': {'zh-CN': '登录', 'en-US': 'Log in'},
    # 登录页侧栏提示：定开环境用固定文案，不拉远程 Heidi tips
    'login.tips_title': {'zh-CN': '提示', 'en-US': 'Did you know?'},
    'login.tips_description': {
        'zh-CN': '可在项目设置中配置云存储同步，自动收集新数据并回传标注结果。',
        'en-US': 'You can sync data from cloud storage providers to collect new items for labeling as they are uploaded.',
    },
    # 登录错误：按稳定 code 渲染（users/forms.py 提供 invalid_credentials / account_disabled）
    'login.invalid_credentials': {
        'zh-CN': '输入的邮箱和密码不匹配。',
        'en-US': "The email and password you entered don't match.",
    },
    'login.account_disabled': {'zh-CN': '该账号已被停用。', 'en-US': 'This account has been disabled.'},
    # 数据管理批量操作标题（GET /api/dm/actions 按 action id 翻译）
    'dm.bulk_actions.retrieve_predictions': {'zh-CN': '获取预测', 'en-US': 'Retrieve Predictions'},
    'dm.bulk_actions.delete_tasks': {'zh-CN': '删除任务', 'en-US': 'Delete Tasks'},
    'dm.bulk_actions.delete_annotations': {'zh-CN': '删除标注', 'en-US': 'Delete Annotations'},
    'dm.bulk_actions.delete_predictions': {'zh-CN': '删除预测', 'en-US': 'Delete Predictions'},
    'dm.bulk_actions.create_annotations_from_predictions': {
        'zh-CN': '从预测创建标注',
        'en-US': 'Create Annotations From Predictions',
    },
    'dm.bulk_actions.generate_next_task': {'zh-CN': '生成下一条任务', 'en-US': 'Generate Next Task'},
    'dm.bulk_actions.remove_duplicated_tasks': {'zh-CN': '移除重复任务', 'en-US': 'Remove Duplicated Tasks'},
    'dm.bulk_actions.cache_labels': {'zh-CN': '缓存标签', 'en-US': 'Cache Labels'},
    # 错误页
    'error_pages.forbidden_heading': {'zh-CN': '抱歉，没有权限执行此操作。', 'en-US': 'Uh oh, this is not permitted.'},
    'error_pages.try_following': {'zh-CN': '可以尝试以下操作：', 'en-US': 'Here’s a few things you can try:'},
    'error_pages.go_back': {'zh-CN': '返回上一页', 'en-US': 'Go Back'},
    'error_pages.go_to_home': {'zh-CN': '回到首页', 'en-US': 'Go to Home'},
    'error_pages.not_found_heading': {'zh-CN': '抱歉，页面不存在。', 'en-US': 'Uh oh, this page doesn’t exist.'},
    'error_pages.not_found_hint': {
        'zh-CN': '项目或页面加载失败，也可能已不存在。请重试或返回。',
        'en-US': 'The project or page could not be loaded or may not exist. Please retry or go back.',
    },
    'error_pages.retry': {'zh-CN': '重试', 'en-US': 'Retry'},
    'error_pages.server_error_heading': {'zh-CN': '抱歉，出了点问题。', 'en-US': 'Uh oh, something went wrong.'},
    'error_pages.refresh': {'zh-CN': '刷新', 'en-US': 'Refresh'},
}


def normalize_locale(value: str | None) -> str:
    """只接受 zh-CN / en-US，其余（含缺失与非法 cookie）一律回落 zh-CN。"""
    return value if value in SUPPORTED_LOCALES else DEFAULT_LOCALE


def has(key: str) -> bool:
    """是否登记了该 key。"""
    return key in STRINGS


def translate(key: str, locale: str | None = None, **kwargs: object) -> str:
    """按 key 取文案；未登记的 key 原样返回，便于发现遗漏。"""
    entry = STRINGS.get(key)
    if entry is None:
        return key
    template = entry.get(normalize_locale(locale)) or entry[DEFAULT_LOCALE]
    if not kwargs:
        return template
    try:
        return template.format(**kwargs)
    except (KeyError, IndexError):
        return template


# 数据管理批量操作：action id（entry_point 函数名）→ 文案 key。未登记的 action 不翻译。
DM_ACTION_TITLE_KEYS: dict[str, str] = {
    'retrieve_tasks_predictions': 'dm.bulk_actions.retrieve_predictions',
    'delete_tasks': 'dm.bulk_actions.delete_tasks',
    'delete_tasks_annotations': 'dm.bulk_actions.delete_annotations',
    'delete_tasks_predictions': 'dm.bulk_actions.delete_predictions',
    'predictions_to_annotations': 'dm.bulk_actions.create_annotations_from_predictions',
    'next_task': 'dm.bulk_actions.generate_next_task',
    'remove_duplicates': 'dm.bulk_actions.remove_duplicated_tasks',
    'cache_labels': 'dm.bulk_actions.cache_labels',
}


def translate_dm_action_title(action_id: str | None, locale: str | None = None) -> str | None:
    """按 action id 取本地化标题；未登记时返回 None，由调用方保留服务端英文 title。"""
    key = DM_ACTION_TITLE_KEYS.get(action_id or '')
    if key is None or not has(key):
        return None
    return translate(key, locale)
