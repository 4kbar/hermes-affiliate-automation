import pytest
from pydantic import SecretStr, ValidationError

from src.affiliate_automation.config import Settings


def test_environment_settings_accept_and_mask_credentials(monkeypatch):
    monkeypatch.setenv("META_ACCESS_TOKEN", "unit-test-meta-token")
    monkeypatch.setenv("DB_PASSWORD", "unit-test-db-password")
    monkeypatch.setenv("APP_PORT", "8123")

    config = Settings(_env_file=None)

    assert config.meta_access_token == SecretStr("unit-test-meta-token")
    assert config.db_password == SecretStr("unit-test-db-password")
    assert config.app_port == 8123
    assert "unit-test-meta-token" not in repr(config)
    assert "unit-test-db-password" not in repr(config)
    assert config.enable_meta_write is False


@pytest.mark.parametrize("version", ["27.0", "v27", "v27.x"])
def test_invalid_meta_api_version_is_rejected(version):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, meta_api_version=version)


def test_meta_write_cannot_be_enabled():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, enable_meta_write=True)
