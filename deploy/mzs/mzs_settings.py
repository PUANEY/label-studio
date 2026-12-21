"""Deployment-only Django settings for the MZS Compose stack."""

from pathlib import Path

from core.settings.label_studio import *  # noqa: F403
from core.settings.label_studio import RQ_QUEUES as NATIVE_QUEUES
from core.settings.label_studio import MZS_ACCESS_ENFORCED

if MZS_ACCESS_ENFORCED is not True:
    raise RuntimeError('Production requires MZS_ACCESS_ENFORCED=true')

DEBUG = False
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
REDIS_ENABLED = True
_redis_password = Path('/run/secrets/redis_password').read_text().strip()
if not _redis_password:
    raise RuntimeError('Empty Redis password')

RQ_QUEUES = {
    name: {**config, 'HOST': 'redis', 'PASSWORD': _redis_password}
    for name, config in NATIVE_QUEUES.items()
}
for name, timeout in {
    'mzs_prelabel_interactive': 180,
    'mzs_prelabel_batch': 600,
    'mzs_delivery': 1800,
    'mzs_maintenance': 600,
}.items():
    RQ_QUEUES[name] = {**RQ_QUEUES['default'], 'DEFAULT_TIMEOUT': timeout}
