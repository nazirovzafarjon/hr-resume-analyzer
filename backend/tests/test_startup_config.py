"""The API refuses to serve production traffic with a forgeable SECRET_KEY.

The production compose once passed `${SECRET_KEY}` straight through, so an
unset variable became an empty key; the app only logged a warning and then
signed every session token with it.
"""

import logging

import pytest

from app import main
from app.core.config import settings

STRONG = "x" * 48


@pytest.mark.parametrize("key", ["", "change-me-in-production", "dev-secret-change-me", "short-but-not-empty"])
def test_weak_key_stops_production_startup(monkeypatch, key):
    monkeypatch.setattr(settings, "DEBUG", False)
    monkeypatch.setattr(settings, "SECRET_KEY", key)
    with pytest.raises(main.InsecureConfigurationError) as error:
        main._check_insecure_configuration()
    # The message names the setting but never echoes its value.
    assert "SECRET_KEY" in str(error.value)
    if key:
        assert key not in str(error.value)


FILE_KEY = "q" * 43  # 32 bytes, url-safe base64


def test_strong_key_starts(monkeypatch):
    monkeypatch.setattr(settings, "DEBUG", False)
    monkeypatch.setattr(settings, "SECRET_KEY", STRONG)
    monkeypatch.setattr(settings, "FILE_ENCRYPTION_KEY", FILE_KEY)
    main._check_insecure_configuration()


def test_unencrypted_file_storage_stops_production_startup(monkeypatch):
    monkeypatch.setattr(settings, "DEBUG", False)
    monkeypatch.setattr(settings, "SECRET_KEY", STRONG)
    monkeypatch.setattr(settings, "FILE_ENCRYPTION_KEY", "")
    with pytest.raises(main.InsecureConfigurationError) as error:
        main._check_insecure_configuration()
    assert "FILE_ENCRYPTION_KEY" in str(error.value)


@pytest.mark.parametrize("key", ["not-base64!!", "c2hvcnQ="])
def test_a_malformed_file_key_stops_startup(monkeypatch, key):
    monkeypatch.setattr(settings, "DEBUG", True)
    monkeypatch.setattr(settings, "SECRET_KEY", STRONG)
    monkeypatch.setattr(settings, "FILE_ENCRYPTION_KEY", key)
    with pytest.raises(main.InsecureConfigurationError) as error:
        main._check_insecure_configuration()
    assert "FILE_ENCRYPTION_KEY" in str(error.value)
    assert key not in str(error.value)


def test_development_only_logs(monkeypatch, caplog):
    monkeypatch.setattr(settings, "DEBUG", True)
    monkeypatch.setattr(settings, "SECRET_KEY", "change-me-in-production")
    with caplog.at_level(logging.INFO, logger="app.main"):
        main._check_insecure_configuration()
    assert "development value" in caplog.text


def test_app_does_not_start_with_a_weak_key_in_production(monkeypatch):
    from fastapi.testclient import TestClient

    monkeypatch.setattr(settings, "DEBUG", False)
    monkeypatch.setattr(settings, "SECRET_KEY", "")
    with pytest.raises(main.InsecureConfigurationError):
        with TestClient(main.create_app()):
            pass
