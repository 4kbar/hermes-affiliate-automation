import asyncio

import httpx
from pydantic import SecretStr

from src.affiliate_automation.config import Settings
from src.affiliate_automation.meta.client import MetaClient
from src.affiliate_automation.meta.readiness import build_meta_readiness_report


def make_client(handler):
    config = Settings(
        _env_file=None,
        meta_access_token=SecretStr("unit-test-meta-token"),
        meta_ad_account_id="act_123456",
    )
    return MetaClient(config=config, transport=httpx.MockTransport(handler))


def test_readiness_empty_account_is_not_reported_as_api_or_permission_error():
    def handler(request):
        assert request.headers["Authorization"] == "Bearer unit-test-meta-token"
        assert "access_token" not in request.url.params
        if request.url.path.endswith("/me/permissions"):
            return httpx.Response(
                200,
                json={"data": [
                    {"permission": "ads_read", "status": "granted"},
                    {"permission": "public_profile", "status": "granted"},
                ]},
                request=request,
            )
        if request.url.path.endswith("/act_123456"):
            return httpx.Response(
                200,
                json={"id": "act_123456", "name": "Test account", "account_status": 1, "currency": "IDR"},
                request=request,
            )
        return httpx.Response(200, json={"data": []}, request=request)

    report = asyncio.run(build_meta_readiness_report(make_client(handler)))

    assert report["readiness"] == "connected_empty"
    assert report["account"] == {
        "id": "act_123***56",
        "name": "Test account",
        "status": "ACTIVE",
        "active": True,
        "currency": "IDR",
    }
    assert report["campaigns"] == {"total": 0, "active": 0, "nonactive": 0, "statuses": {}}
    assert report["permissions"]["ads_read_granted"] is True
    assert report["endpoints"]["sample_campaign_insights"]["status"] == "skipped_empty_collection"
    assert "No campaigns are visible" in report["warnings"][0]
    assert "unit-test-meta-token" not in str(report)


def test_readiness_counts_campaign_statuses_and_checks_object_insights():
    def handler(request):
        path = request.url.path
        if path.endswith("/me/permissions"):
            body = {"data": [{"permission": "ads_read", "status": "granted"}]}
        elif path.endswith("/act_123456"):
            body = {"id": "act_123456", "name": "Test account", "account_status": 1, "currency": "IDR"}
        elif path.endswith("/campaigns"):
            body = {"data": [
                {"id": "12345", "name": "A", "status": "ACTIVE", "effective_status": "ACTIVE"},
                {"id": "12346", "name": "B", "status": "PAUSED", "effective_status": "PAUSED"},
            ]}
        elif path.endswith("/adsets"):
            body = {"data": [{"id": "8001"}]}
        elif path.endswith("/ads"):
            body = {"data": [{"id": "7001"}]}
        elif path.endswith("/insights"):
            body = {"data": [{"spend": "1.00"}]}
        else:
            body = {"data": []}
        return httpx.Response(200, json=body, request=request)

    report = asyncio.run(build_meta_readiness_report(make_client(handler)))

    assert report["readiness"] == "connected_with_campaigns"
    assert report["campaigns"] == {
        "total": 2,
        "active": 1,
        "nonactive": 1,
        "statuses": {"ACTIVE": 1, "PAUSED": 1},
    }
    assert report["ad_sets"]["total"] == 1
    assert report["ads"]["total"] == 1
    assert report["insights"]["campaign_sample_status"] == "ok"
    assert report["insights"]["ad_sample_status"] == "ok"


def test_readiness_reports_permission_denial_without_raw_meta_error():
    def handler(request):
        if request.url.path.endswith("/me/permissions"):
            return httpx.Response(
                400,
                json={"error": {"code": 200, "message": "sensitive raw detail"}},
                request=request,
            )
        if request.url.path.endswith("/act_123456"):
            return httpx.Response(
                200,
                json={"id": "act_123456", "name": "Test account", "account_status": 1},
                request=request,
            )
        return httpx.Response(200, json={"data": []}, request=request)

    report = asyncio.run(build_meta_readiness_report(make_client(handler)))

    assert report["readiness"] == "needs_attention"
    assert report["permissions"]["ads_read_granted"] is None
    assert report["endpoints"]["permissions"]["status"] == "error"
    assert report["endpoints"]["permissions"]["error"]["category"] == "permission_denied"
    assert "sensitive raw detail" not in str(report)


def test_readiness_authentication_failure_does_not_misreport_empty_account():
    def handler(request):
        return httpx.Response(
            401,
            json={"error": {"code": 190, "error_subcode": 463, "message": "raw auth detail"}},
            request=request,
        )

    report = asyncio.run(build_meta_readiness_report(make_client(handler)))

    assert report["readiness"] == "needs_attention"
    assert report["campaigns"]["total"] is None
    assert report["campaigns"]["active"] is None
    assert report["ad_sets"]["total"] is None
    assert report["ads"]["total"] is None
    assert report["permissions"]["ads_read_granted"] is None
    assert report["endpoints"]["campaigns"]["error"]["category"] == "authentication_rejected"
    assert any("count is unavailable" in warning for warning in report["warnings"])
    assert "raw auth detail" not in str(report)


def test_readiness_flags_inactive_ad_account():
    def handler(request):
        if request.url.path.endswith("/me/permissions"):
            body = {"data": [{"permission": "ads_read", "status": "granted"}]}
        elif request.url.path.endswith("/act_123456"):
            body = {"id": "act_123456", "name": "Test account", "account_status": 2}
        else:
            body = {"data": []}
        return httpx.Response(200, json=body, request=request)

    report = asyncio.run(build_meta_readiness_report(make_client(handler)))

    assert report["readiness"] == "needs_attention"
    assert report["account"]["status"] == "DISABLED"
    assert report["account"]["active"] is False
