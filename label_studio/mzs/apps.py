from django.apps import AppConfig


class MzsConfig(AppConfig):
    name = 'mzs'

    def ready(self):
        from .access import signals  # noqa: F401
