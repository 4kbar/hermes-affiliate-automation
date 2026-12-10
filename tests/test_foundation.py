import asyncio

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine

from src.affiliate_automation import db
from src.affiliate_automation.api import main
from src.affiliate_automation.config import Settings
from src.affiliate_automation.db import DatabaseConfigurationError
from src.affiliate_automation.logging_config import JsonLogFormatter
from src.affiliate_automation.meta.client import (
    MetaAuthenticationError,
    MetaPermissionError,
    MetaRateLimitError,
)


def test_database_settings_validation_uses_central_settings():
    config = Settings(
        _env_file=None,
        db_user="",
        db_password="",
        db_name="",
    )
    with pytest.raises(DatabaseConfigurationError) as error:
        db.validate_database_settings(config)

    assert "DB_USER" in str(error.value)
    assert "DB_PASSWORD" in str(error.value)
    assert "DB_NAME" in str(error.value)
    assert "unit-test-db-password" not in str(error.value)


def test_database_validation_never_echoes_configured_password():
    config = Settings(
        _env_file=None,
        db_user="",
        db_password="unit-test-db-password",
        db_name="",
    )
    with pytest.raises(DatabaseConfigurationError) as error:
        db.validate_database_settings(config)
    assert "unit-test-db-password" not in str(error.value)


def test_database_url_masks_password():
    config = Settings(
        _env_file=None,
        db_user="test-user",
        db_password="unit-test-db-password",
        db_name="test-db",
    )
    url = db.make_database_url(config)

    assert url.password == "unit-test-db-password"
    assert "unit-test-db-password" not in url.render_as_string(hide_password=True)


def test_database_health_runs_select_one_without_postgres(monkeypatch):
    sqlite_engine = create_engine("sqlite://")
    monkeypatch.setattr(main, "engine", sqlite_engine)
    monkeypatch.setattr(main, "validate_database_settings", lambda: None)

    try:
        assert asyncio.run(main.database_health()) == {"status": "ok"}
    finally:
        sqlite_engine.dispose()


def test_database_health_maps_incomplete_configuration(monkeypatch):
    def missing_configuration():
        raise DatabaseConfigurationError("DB_PASSWORD is missing")

    monkeypatch.setattr(main, "validate_database_settings", missing_configuration)

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.database_health())

    assert error.value.status_code == 503
    assert "DB_PASSWORD" not in error.value.detail


def test_meta_error_mapping_has_stable_status_codes():
    timeout = main._meta_http_error("account", httpx.TimeoutException("timeout"))
    assert timeout.status_code == 504

    response = httpx.Response(
        429,
        request=httpx.Request("GET", "https://graph.facebook.com/test"),
    )
    rate_limit = main._meta_http_error(
        "insights",
        httpx.HTTPStatusError("rate limited", request=response.request, response=response),
    )
    assert rate_limit.status_code == 503

    invalid_parameters = main._meta_http_error("campaigns", ValueError("bad cursor"))
    assert invalid_parameters.status_code == 422

    throttled = main._meta_http_error("campaigns", MetaRateLimitError("rate limit"))
    assert throttled.status_code == 503

    expired_token = main._meta_http_error("campaigns", MetaAuthenticationError("expired"))
    assert expired_token.status_code == 503

    missing_permission = main._meta_http_error("campaigns", MetaPermissionError("permission"))
    assert missing_permission.status_code == 503


def test_meta_read_routes_forward_cursor_parameters(monkeypatch):
    calls = []

    class FakeMetaClient:
        async def list_campaigns(self, **kwargs):
            calls.append(("campaigns", kwargs))
            return {"data": []}

        async def list_ad_sets(self, **kwargs):
            calls.append(("adsets", kwargs))
            return {"data": []}

        async def list_ads(self, **kwargs):
            calls.append(("ads", kwargs))
            return {"data": []}

        async def get_insights(self, **kwargs):
            calls.append(("account_insights", kwargs))
            return {"data": []}

    monkeypatch.setattr(main, "MetaClient", FakeMetaClient)

    assert asyncio.run(main.meta_campaigns(limit=5, after="c1")) == {"data": []}
    assert asyncio.run(main.meta_ad_sets(limit=6, after="c2")) == {"data": []}
    assert asyncio.run(main.meta_ads(limit=7, after="c3")) == {"data": []}
    assert asyncio.run(main.meta_insights(limit=8, after="c4")) == {"data": []}
    assert calls == [
        ("campaigns", {"limit": 5, "after": "c1"}),
        ("adsets", {"limit": 6, "after": "c2"}),
        ("ads", {"limit": 7, "after": "c3"}),
        ("account_insights", {"limit": 8, "after": "c4"}),
    ]


def test_json_logging_redacts_common_secret_fields():
    import json
    import logging

    record = logging.LogRecord(
        name="test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="Authorization: Bearer fake-token password=fake-password",
        args=(),
        exc_info=None,
    )
    output = JsonLogFormatter().format(record)
    parsed = json.loads(output)

    assert parsed["level"] == "error"
    assert "fake-token" not in output
    assert "fake-password" not in output
