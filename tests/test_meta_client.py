import asyncio

import httpx
import pytest
from pydantic import SecretStr

from src.affiliate_automation.config import Settings
from src.affiliate_automation.meta.client import (
    MetaAuthenticationError,
    MetaClient,
    MetaConfigurationError,
    MetaRateLimitError,
)


def make_settings(token="unit-test-meta-token", account_id="123456"):
    return Settings(
        _env_file=None,
        meta_access_token=SecretStr(token),
        meta_ad_account_id=account_id,
    )


def test_get_account_uses_authorization_header_and_read_only_request():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={"id": "act_123456", "name": "Test account"},
            request=request,
        )

    client = MetaClient(
        config=make_settings(account_id="act_123456"),
        transport=httpx.MockTransport(handler),
    )
    result = asyncio.run(client.get_account())

    assert result["id"] == "act_123456"
    assert requests[0].method == "GET"
    assert requests[0].headers["Authorization"] == "Bearer unit-test-meta-token"
    assert "access_token" not in requests[0].url.params
    assert requests[0].url.path.endswith("/act_123456")


def test_get_insights_is_mocked_and_token_is_not_in_url():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"data": []}, request=request)

    client = MetaClient(
        config=make_settings(),
        transport=httpx.MockTransport(handler),
    )
    assert asyncio.run(client.get_insights()) == {"data": []}
    assert requests[0].method == "GET"
    assert requests[0].headers["Authorization"] == "Bearer unit-test-meta-token"
    assert "access_token" not in requests[0].url.params
    assert requests[0].url.path.endswith("/act_123456/insights")


def test_campaign_list_uses_cursor_pagination_and_hides_meta_next_url():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            json={
                "data": [{"id": "123"}],
                "paging": {
                    "next": "https://graph.facebook.com/v27.0/act_123456/campaigns?access_token=secret&after=next-cursor",
                    "cursors": {"after": "next-cursor"},
                },
            },
            request=request,
        )

    client = MetaClient(
        config=make_settings(),
        transport=httpx.MockTransport(handler),
    )
    result = asyncio.run(client.list_campaigns(limit=10, after="prior-cursor"))

    assert requests[0].url.path.endswith("/act_123456/campaigns")
    assert requests[0].url.params["limit"] == "10"
    assert requests[0].url.params["after"] == "prior-cursor"
    assert "access_token" not in requests[0].url.params
    assert "access_token" not in str(result)
    assert result["paging"] == {"has_more": True, "cursors": {"after": "next-cursor"}}


def test_ad_and_campaign_insights_use_read_only_object_endpoints():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"data": []}, request=request)

    client = MetaClient(config=make_settings(), transport=httpx.MockTransport(handler))
    asyncio.run(client.get_campaign_insights("12345"))
    asyncio.run(client.get_ad_insights("67890"))

    assert requests[0].method == requests[1].method == "GET"
    assert requests[0].url.path.endswith("/12345/insights")
    assert requests[0].url.params["level"] == "campaign"
    assert requests[0].url.params["time_increment"] == "1"
    assert requests[1].url.path.endswith("/67890/insights")
    assert requests[1].url.params["level"] == "ad"
    assert requests[1].url.params["time_increment"] == "1"


def test_campaign_insights_accept_current_meta_date_preset():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"data": []}, request=request)

    client = MetaClient(config=make_settings(), transport=httpx.MockTransport(handler))
    asyncio.run(client.get_campaign_insights("12345", date_preset="last_28d"))
    assert requests[0].url.params["date_preset"] == "last_28d"

    with pytest.raises(ValueError):
        asyncio.run(client.get_campaign_insights("12345", date_preset="lifetime"))
    assert len(requests) == 1


def test_retry_is_bounded_and_handles_rate_limit(monkeypatch):
    requests = []

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"}, request=request)
        return httpx.Response(200, json={"data": []}, request=request)

    async def no_wait(_seconds):
        return None

    monkeypatch.setattr("src.affiliate_automation.meta.client.asyncio.sleep", no_wait)
    client = MetaClient(config=make_settings(), transport=httpx.MockTransport(handler))

    assert asyncio.run(client.list_ads()) == {"data": []}
    assert len(requests) == 2


def test_graph_rate_limit_error_is_not_retried():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            400,
            json={"error": {"code": 17, "message": "rate limited"}},
            request=request,
        )

    client = MetaClient(config=make_settings(), transport=httpx.MockTransport(handler))
    with pytest.raises(MetaRateLimitError):
        asyncio.run(client.list_campaigns())
    assert len(requests) == 1


def test_expired_access_token_has_safe_auth_error_and_is_not_retried():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            401,
            json={"error": {"code": 190, "error_subcode": 463, "type": "OAuthException"}},
            request=request,
        )

    client = MetaClient(config=make_settings(), transport=httpx.MockTransport(handler))
    with pytest.raises(MetaAuthenticationError) as error:
        asyncio.run(client.list_campaigns())
    assert "unit-test-meta-token" not in str(error.value)
    assert len(requests) == 1


def test_http_429_without_retry_after_is_not_retried():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(429, json={"error": "rate limited"}, request=request)

    client = MetaClient(config=make_settings(), transport=httpx.MockTransport(handler))
    with pytest.raises(httpx.HTTPStatusError):
        asyncio.run(client.list_campaigns())
    assert len(requests) == 1


@pytest.mark.parametrize(
    ("token", "account_id"),
    [("", "123456"), ("fake-token", ""), ("fake-token", "not-an-id")],
)
def test_meta_configuration_is_validated_before_request(token, account_id):
    client = MetaClient(config=make_settings(token, account_id))

    with pytest.raises(MetaConfigurationError):
        asyncio.run(client.get_account())
