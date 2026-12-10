import logging
import httpx
from fastapi import FastAPI, HTTPException, Query
from sqlalchemy import text

from src.affiliate_automation.db import (
    DatabaseConfigurationError,
    engine,
    validate_database_settings,
)
from src.affiliate_automation.logging_config import configure_logging
from src.affiliate_automation.meta.client import (
    MetaAuthenticationError,
    MetaClient,
    MetaConfigurationError,
    MetaPermissionError,
    MetaRateLimitError,
    MetaResponseError,
)

configure_logging()
logger = logging.getLogger(__name__)

app = FastAPI(title="Hermes Affiliate Ads Automation", version="0.3.0")


@app.get("/health")
def health():
    return {"status": "ok"}


def _meta_http_error(operation: str, error: Exception) -> HTTPException:
    if isinstance(error, MetaAuthenticationError):
        logger.error(
            "Meta access token was rejected",
            extra={"event": "meta_authentication_error", "operation": operation,
                   "error_type": type(error).__name__},
        )
        return HTTPException(503, "Meta access token is invalid or expired. Refresh it locally.")

    if isinstance(error, MetaPermissionError):
        logger.error(
            "Meta read permission is missing",
            extra={"event": "meta_permission_error", "operation": operation,
                   "error_type": type(error).__name__},
        )
        return HTTPException(503, "Meta app or account lacks required read permission.")

    if isinstance(error, MetaRateLimitError):
        logger.warning(
            "Meta rate limit reached",
            extra={"event": "meta_rate_limit", "operation": operation,
                   "error_type": type(error).__name__},
        )
        return HTTPException(503, "Meta API rate limit reached. Retry later.")

    if isinstance(error, MetaConfigurationError):
        logger.warning(
            "Meta configuration is invalid",
            extra={"event": "meta_configuration_error", "operation": operation,
                   "error_type": type(error).__name__},
        )
        return HTTPException(503, "Meta integration is not configured correctly.")

    if isinstance(error, ValueError):
        return HTTPException(422, "Meta request parameters are invalid.")

    if isinstance(error, MetaResponseError):
        logger.warning(
            "Meta returned an unexpected response format",
            extra={"event": "meta_response_error", "operation": operation,
                   "error_type": type(error).__name__},
        )
        return HTTPException(502, "Meta API returned an invalid response.")

    if isinstance(error, httpx.TimeoutException):
        logger.warning(
            "Meta request timed out",
            extra={"event": "meta_timeout", "operation": operation,
                   "error_type": type(error).__name__},
        )
        return HTTPException(504, "Meta request timed out.")

    if isinstance(error, httpx.HTTPStatusError):
        status_code = error.response.status_code
        logger.warning(
            "Meta returned an unsuccessful response",
            extra={"event": "meta_http_error", "operation": operation,
                   "status_code": status_code, "error_type": type(error).__name__},
        )
        if status_code == 429:
            return HTTPException(503, "Meta API rate limit reached. Retry later.")
        return HTTPException(502, "Meta API rejected the request.")

    if isinstance(error, httpx.RequestError):
        logger.warning(
            "Meta request could not be completed",
            extra={"event": "meta_transport_error", "operation": operation,
                   "error_type": type(error).__name__},
        )
        return HTTPException(502, "Meta API is unavailable.")

    logger.error(
        "Unexpected Meta integration error",
        extra={"event": "meta_unexpected_error", "operation": operation,
               "error_type": type(error).__name__},
    )
    return HTTPException(500, "Meta integration encountered an internal error.")


@app.get("/meta/account")
async def meta_account():
    try:
        return await MetaClient().get_account()
    except Exception as exc:
        raise _meta_http_error("account", exc) from exc


@app.get("/meta/insights")
async def meta_insights(
    limit: int = Query(default=25, ge=1, le=100),
    after: str | None = Query(default=None, min_length=1, max_length=2048),
):
    try:
        return await MetaClient().get_insights(limit=limit, after=after)
    except Exception as exc:
        raise _meta_http_error("insights", exc) from exc


@app.get("/meta/campaigns")
async def meta_campaigns(
    limit: int = Query(default=25, ge=1, le=100),
    after: str | None = Query(default=None, min_length=1, max_length=2048),
):
    try:
        return await MetaClient().list_campaigns(limit=limit, after=after)
    except Exception as exc:
        raise _meta_http_error("campaigns", exc) from exc


@app.get("/meta/adsets")
async def meta_ad_sets(
    limit: int = Query(default=25, ge=1, le=100),
    after: str | None = Query(default=None, min_length=1, max_length=2048),
):
    try:
        return await MetaClient().list_ad_sets(limit=limit, after=after)
    except Exception as exc:
        raise _meta_http_error("adsets", exc) from exc


@app.get("/meta/ads")
async def meta_ads(
    limit: int = Query(default=25, ge=1, le=100),
    after: str | None = Query(default=None, min_length=1, max_length=2048),
):
    try:
        return await MetaClient().list_ads(limit=limit, after=after)
    except Exception as exc:
        raise _meta_http_error("ads", exc) from exc


@app.get("/meta/insights/campaign/{campaign_id}")
async def meta_campaign_insights(
    campaign_id: str,
    limit: int = Query(default=25, ge=1, le=100),
    after: str | None = Query(default=None, min_length=1, max_length=2048),
    date_preset: str = Query(default="last_7d", min_length=1, max_length=30),
):
    try:
        return await MetaClient().get_campaign_insights(
            campaign_id, limit=limit, after=after, date_preset=date_preset,
        )
    except Exception as exc:
        raise _meta_http_error("campaign_insights", exc) from exc


@app.get("/meta/insights/ad/{ad_id}")
async def meta_ad_insights(
    ad_id: str,
    limit: int = Query(default=25, ge=1, le=100),
    after: str | None = Query(default=None, min_length=1, max_length=2048),
    date_preset: str = Query(default="last_7d", min_length=1, max_length=30),
):
    try:
        return await MetaClient().get_ad_insights(
            ad_id, limit=limit, after=after, date_preset=date_preset,
        )
    except Exception as exc:
        raise _meta_http_error("ad_insights", exc) from exc


@app.get("/db/health")
async def database_health():
    try:
        validate_database_settings()
        with engine.connect() as connection:
            connection.execute(text("SELECT 1")).scalar_one()
        return {"status": "ok"}
    except DatabaseConfigurationError as exc:
        logger.error(
            "PostgreSQL configuration is invalid",
            extra={"event": "database_configuration_error",
                   "error_type": type(exc).__name__},
        )
        raise HTTPException(503, "Database configuration is incomplete.") from exc
    except Exception as exc:
        logger.error(
            "PostgreSQL health check failed",
            extra={"event": "database_connection_error",
                   "error_type": type(exc).__name__},
        )
        raise HTTPException(503, "Database connection unavailable.") from exc
