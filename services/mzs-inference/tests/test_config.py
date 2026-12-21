"""Fail-closed configuration."""

from __future__ import annotations

import pytest

from mzs_inference.config import Config, ConfigError

GOOD = {"MZS_INFERENCE_AUTH_TOKEN": "a" * 64}


def test_valid_minimal_config():
    cfg = Config.from_env(GOOD)
    assert cfg.device == "cpu"
    assert cfg.max_batch_items == 16
    assert cfg.default_min_score == 0.35
    assert cfg.tls_cert_file is None
    redacted = cfg.redacted()
    assert "a" * 64 not in str(redacted)


def test_missing_credential_refuses_to_start():
    with pytest.raises(ConfigError, match="missing service credential"):
        Config.from_env({})


def test_short_credential_refuses_to_start():
    with pytest.raises(ConfigError, match="32-512 characters"):
        Config.from_env({"MZS_INFERENCE_AUTH_TOKEN": "too-short"})


def test_credential_with_header_unsafe_characters_refuses_to_start():
    with pytest.raises(ConfigError, match="b64token"):
        Config.from_env({"MZS_INFERENCE_AUTH_TOKEN": "x" * 40 + "\nInjected: 1"})


def test_credential_from_file(tmp_path):
    token_file = tmp_path / "token"
    token_file.write_text("f" * 64 + "\n")
    cfg = Config.from_env({"MZS_INFERENCE_AUTH_TOKEN_FILE": str(token_file)})
    assert cfg.auth_token == "f" * 64


def test_both_credential_sources_is_an_error():
    with pytest.raises(ConfigError, match="only one of"):
        Config.from_env({**GOOD, "MZS_INFERENCE_AUTH_TOKEN_FILE": "/nonexistent"})


@pytest.mark.parametrize(
    "env, fragment",
    [
        ({"MZS_INFERENCE_DEVICE": "gpu"}, "DEVICE must be one of"),
        ({"MZS_INFERENCE_MAX_BATCH_ITEMS": "0"}, "MAX_BATCH_ITEMS must be in"),
        ({"MZS_INFERENCE_DEFAULT_MIN_SCORE": "1.5"}, "DEFAULT_MIN_SCORE must be in"),
        ({"MZS_INFERENCE_MAX_IMAGE_BYTES": "16777216"}, "at most half of"),
        ({"MZS_INFERENCE_ITEM_TIMEOUT_MS": "60000"}, "must not exceed"),
        ({"MZS_INFERENCE_TLS_CERT_FILE": "/nonexistent.crt"}, "must be set together"),
        ({"MZS_INFERENCE_PORT": "abc"}, "PORT must be an integer"),
    ],
)
def test_invalid_limits_are_rejected(env, fragment):
    with pytest.raises(ConfigError, match=fragment):
        Config.from_env({**GOOD, **env})


def test_all_errors_reported_together():
    with pytest.raises(ConfigError) as info:
        Config.from_env({"MZS_INFERENCE_DEVICE": "tpu", "MZS_INFERENCE_PORT": "x"})
    assert "DEVICE" in str(info.value) and "PORT" in str(info.value)
