from __future__ import annotations

import sys
from pathlib import Path

import pytest

SERVICE_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(SERVICE_ROOT / "tools"))

from mzs_inference.config import Config  # noqa: E402
from mzs_inference.http import create_app  # noqa: E402

from helpers import TOKEN  # noqa: E402


def make_config(**overrides) -> Config:
    base = dict(auth_token=TOKEN, models_dir=SERVICE_ROOT / "models", device="cpu")
    base.update(overrides)
    return Config(**base)


@pytest.fixture(scope="session")
def config() -> Config:
    return make_config()


@pytest.fixture(scope="session")
def app(config: Config):
    application = create_app(config)
    application.ensure_started()
    yield application
    application._stop()
