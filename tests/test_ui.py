import json
import os
import runpy
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from src.affiliate_automation.analytics.report import ReportExecutionError, STAGING_DATABASE
from src.affiliate_automation.models import (
    AdCampaign,
    AdPerformance,
    AffiliateCommission,
    AffiliateProduct,
    ApprovalRequest,
    Base,
)
from src.affiliate_automation.pilot.definition import Creative, PilotDefinition, save
from src.affiliate_automation.ui import __main__ as ui_main
from src.affiliate_automation.ui.app import create_app
from src.affiliate_automation.ui.backend import Backend
from src.affiliate_automation.ui.security import ACCESS_COOKIE, UiSecurity, UiStartupError, is_loopback

TODAY = date(2026, 12, 4)  # overview covers 2026-11-27 .. 2026-12-03
D1, D2, D3 = date(2026, 12, 1), date(2026, 12, 2), date(2026, 12, 3)
NOW = datetime(2026, 12, 4, 9, 0, tzinfo=timezone.utc)
TOKEN, CSRF = "test-access-token", "test-csrf-token"
SECURITY = UiSecurity(
    access_token=TOKEN, csrf_token=CSRF,
    allowed_hosts=frozenset({"testserver"}), allowed_origins=frozenset({"http://testserver"}),
)


def memory_engine():
    # Routes run in a worker thread: share one in-memory connection across threads.
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    return engine


def settings(tmp_path: Path, **overrides) -> SimpleNamespace:
    values = dict(
        db_name=STAGING_DATABASE,
        ads_max_campaign_daily_budget=50000, ads_max_account_daily_budget=50000,
        ads_min_daily_budget=10000, ads_max_budget_increase_pct=20, ads_approval_ttl_hours=24,
        ads_sub_id_prefix="meta",
        ads_kill_switch_path=str(tmp_path / "kill_switch.json"),
        pilot_file_path=str(tmp_path / "pilot.json"),
    )
    values.update(overrides)
    return SimpleNamespace(**values)


@pytest.fixture
def session():
    engine = memory_engine()
    with Session(engine) as db:
        product = AffiliateProduct(product_name="Masker <img src=x>", shop_product_id="900")
        db.add(product)
        db.flush()
        campaign = AdCampaign(meta_campaign_id="120001", campaign_name="Pilot <b>masker</b>",
                              product_id=product.id, status="ACTIVE", daily_budget=Decimal("50000"),
                              currency="IDR")
        db.add(campaign)
        db.flush()
        for day in (D1, D2, D3):
            db.add(AdPerformance(campaign_id=campaign.id, report_date=day, spend=Decimal("50000"),
                                 impressions=1000, clicks=40))
        db.add_all([
            AffiliateCommission(order_ref=f"A{index}", product_id=product.id, order_date=day,
                                commission_status="Selesai", estimated_commission=Decimal("20000"),
                                validated_commission=Decimal("20000"), sub_ids="meta_pilot1")
            for index, day in enumerate((D1, D2, D3))
        ])
        db.add_all([
            ApprovalRequest(campaign_id=campaign.id, action="set_daily_budget", status="pending",
                            reason="Naikkan <script>alert(1)</script> budget", new_budget=Decimal("45000"),
                            requested_by="akbar", expires_at=NOW + timedelta(hours=5)),
            ApprovalRequest(campaign_id=campaign.id, action="pause_campaign", status="approved",
                            reason="Uji pause pilot", requested_by="akbar", approved_by="akbar",
                            expires_at=NOW - timedelta(hours=1)),
            ApprovalRequest(campaign_id=campaign.id, action="resume_campaign", status="rejected",
                            reason="Sudah ditolak", requested_by="akbar"),
        ])
        db.commit()
        yield db
    engine.dispose()


def backend(session, tmp_path, **overrides) -> Backend:
    return Backend(settings(tmp_path, **overrides), reader=lambda job: job(session), today=lambda: TODAY,
                   clock=lambda: NOW)


def client(app_backend: Backend, *, authed: bool = True) -> TestClient:
    test_client = TestClient(create_app(backend=app_backend, security=SECURITY))
    if authed:
        test_client.cookies.set(ACCESS_COOKIE, TOKEN)
    return test_client


def write_pilot(tmp_path: Path, **overrides) -> None:
    values = dict(
        shop_product_id="900", meta_campaign_id="120001", sub_id="meta_pilot1",
        daily_budget=Decimal("50000"), start_date=D1, planned_days=14,
        creative=Creative(source="own", reference="D:/videos/masker.mp4"), created_by="Akbar",
    )
    values.update(overrides)
    save(PilotDefinition(**values), tmp_path / "pilot.json")


def release_kill_switch(tmp_path: Path) -> None:
    (tmp_path / "kill_switch.json").write_text(json.dumps({"engaged": False, "reason": "pilot jalan",
                                                           "changed_by": "akbar"}), encoding="utf-8")


# -- access control -------------------------------------------------------------


def test_requests_without_token_are_refused(session, tmp_path):
    response = client(backend(session, tmp_path), authed=False).get("/")
    assert response.status_code == 401
    assert "Masker" not in response.text and "120001" not in response.text


def test_wrong_token_is_refused(session, tmp_path):
    test_client = client(backend(session, tmp_path), authed=False)
    assert test_client.get("/?token=wrong", follow_redirects=False).status_code == 401
    test_client.cookies.set(ACCESS_COOKIE, "wrong")
    assert test_client.get("/").status_code == 401


def test_token_url_sets_strict_cookie_and_drops_token(session, tmp_path):
    test_client = client(backend(session, tmp_path), authed=False)

    response = test_client.get(f"/?token={TOKEN}&x=1", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/?x=1"
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=strict" in cookie
    assert test_client.get("/").status_code == 200


def test_token_in_a_post_is_refused(session, tmp_path):
    test_client = client(backend(session, tmp_path), authed=False)
    response = test_client.post(f"/?token={TOKEN}", headers={"origin": "http://testserver"},
                                follow_redirects=False)
    assert response.status_code == 401


def test_foreign_host_header_is_refused_even_with_cookie(session, tmp_path):
    response = client(backend(session, tmp_path)).get("/", headers={"host": "evil.example:8765"})
    assert response.status_code == 400
    assert "120001" not in response.text


@pytest.mark.parametrize("headers", [{}, {"origin": "http://evil.example"}, {"origin": "null"}])
def test_post_needs_own_origin(session, tmp_path, headers):
    response = client(backend(session, tmp_path)).post("/", headers=headers)
    assert response.status_code == 403


def test_post_with_own_origin_passes_the_guard(session, tmp_path):
    # Stage 1 has no form routes yet: the guard lets it through and routing answers 405.
    response = client(backend(session, tmp_path)).post("/", headers={"origin": "http://testserver"})
    assert response.status_code == 405


def test_security_headers_and_no_api_docs(session, tmp_path):
    test_client = client(backend(session, tmp_path))
    response = test_client.get("/")
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert client(backend(session, tmp_path), authed=False).get("/").headers["x-frame-options"] == "DENY"
    for path in ("/docs", "/redoc", "/openapi.json"):
        assert test_client.get(path).status_code == 404


def test_csrf_and_loopback_helpers():
    assert SECURITY.check_csrf(CSRF)
    assert not SECURITY.check_csrf(None) and not SECURITY.check_csrf("") and not SECURITY.check_csrf("x")
    assert is_loopback("127.0.0.1") and is_loopback("::1")
    assert not is_loopback("0.0.0.0") and not is_loopback("192.168.1.5") and not is_loopback("localhost")


def test_server_security_is_random_and_bound_to_the_port():
    first, second = UiSecurity.for_server("127.0.0.1", 8765), UiSecurity.for_server("127.0.0.1", 8765)
    assert first.access_token != second.access_token and first.csrf_token != second.csrf_token
    assert first.host_allowed("127.0.0.1:8765") and first.host_allowed("LOCALHOST:8765")
    assert not first.host_allowed("127.0.0.1:9999") and not first.host_allowed("127.0.0.1")
    assert first.origin_allowed("http://127.0.0.1:8765") and not first.origin_allowed("https://127.0.0.1:8765")
    with pytest.raises(UiStartupError):
        UiSecurity.for_server("0.0.0.0", 8765)


# -- overview ---------------------------------------------------------------------


def test_overview_shows_kpis_approvals_and_freshness(session, tmp_path):
    release_kill_switch(tmp_path)
    page = client(backend(session, tmp_path)).get("/").text

    assert "Ringkasan" in page and "2026-11-27 s/d 2026-12-03" in page
    assert "Rp 60.000" in page and "Rp 150.000" in page  # commission and spend
    assert "0,40" in page.split("ROAS iklan")[1][:80]
    assert "Data terakhir: komisi s/d 2026-12-03 · spend Meta s/d 2026-12-03" in page
    assert "✓ Kill switch tidak aktif." in page
    approvals = page.split("<h2>Approval</h2>")[1]
    assert "Ubah budget harian → Rp 45.000" in approvals and "Pause kampanye" in approvals
    assert "Sudah ditolak" not in approvals  # closed requests are not listed
    assert approvals.count("⚠ lewat tenggat") == 1


def test_overview_counts_open_requests(session, tmp_path):
    data = backend(session, tmp_path).overview()
    assert (data["approvals"]["pending"], data["approvals"]["approved"], data["approvals"]["overdue"]) == (1, 1, 1)
    assert [item["id"] for item in data["approvals"]["open"]] == [1, 2]
    assert data["kpis"]["spend"] == Decimal("150000")


def test_overview_escapes_data(session, tmp_path):
    page = client(backend(session, tmp_path)).get("/").text
    assert "<script>alert(1)</script>" not in page
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in page
    alerts = page.split("<h2>Alert</h2>")[1]
    assert "rekomendasi STOP" in alerts  # ROAS 0,4 after Rp 150.000 spend
    assert "<img src=x>" not in page and "Masker &lt;img src=x&gt;" in alerts


def test_missing_kill_switch_file_shows_engaged(session, tmp_path):
    page = client(backend(session, tmp_path)).get("/").text
    assert "Kill switch AKTIF" in page and "file is missing" in page


def test_overview_without_pilot(session, tmp_path):
    page = client(backend(session, tmp_path)).get("/").text
    assert "Belum ada pilot yang didefinisikan." in page and "pilot init" in page


def test_overview_with_running_pilot(session, tmp_path):
    write_pilot(tmp_path)
    page = client(backend(session, tmp_path)).get("/").text
    pilot = page.split("<h2>Pilot</h2>")[1].split("</section>")[0]
    assert "Hari 3/14" in pilot and "kampanye 120001 (ACTIVE)" in pilot
    assert "Rp 150.000" in pilot and "dari Rp 700.000" in pilot  # 14 x 50.000
    # ROAS 0,40 after 150.000 spend over 3 days is below the 1,20 stop level.
    assert "0,40" in pilot and "stop bila &lt; 1,20" in pilot
    assert "▲ Stop" in pilot and "STOP di Ads Manager" in pilot


def test_overview_with_future_pilot(session, tmp_path):
    write_pilot(tmp_path, start_date=TODAY + timedelta(days=3))
    page = client(backend(session, tmp_path)).get("/").text
    assert "Pilot mulai 2026-12-07" in page


def test_overview_with_unreadable_pilot_file(session, tmp_path):
    (tmp_path / "pilot.json").write_text("{not json", encoding="utf-8")
    page = client(backend(session, tmp_path)).get("/").text
    assert "Belum ada pilot yang didefinisikan." in page and "unreadable" in page


def test_overview_on_empty_database(tmp_path):
    engine = memory_engine()
    with Session(engine) as db:
        page = client(backend(db, tmp_path)).get("/").text
    assert "✓ Tidak ada permintaan terbuka." in page and "✓ Tidak ada alert" in page
    assert "spend Meta s/d belum ada" in page


def test_read_failure_shows_safe_message(tmp_path):
    def failing(job):
        raise ReportExecutionError("Report query failed; check staging database availability.")

    response = client(Backend(settings(tmp_path), reader=failing, today=lambda: TODAY)).get("/")
    assert response.status_code == 503 and "staging database availability" in response.text


def test_unexpected_error_hides_details(tmp_path):
    def broken(job):
        raise RuntimeError("password=secret")

    response = client(Backend(settings(tmp_path), reader=broken, today=lambda: TODAY)).get("/")
    assert response.status_code == 500 and "secret" not in response.text


def test_real_reader_refuses_non_staging_engine(tmp_path):
    engine = create_engine("sqlite://")
    response = client(Backend(settings(tmp_path), engine_obj=engine, today=lambda: TODAY)).get("/")
    assert response.status_code == 503 and "staging" in response.text


# -- startup ----------------------------------------------------------------------


def test_main_refuses_non_loopback_host(tmp_path, capsys):
    calls = []
    code = ui_main.main(["--host", "0.0.0.0"], settings_obj=settings(tmp_path),
                        run=lambda *a, **k: calls.append(k), open_browser=calls.append)
    assert code == 2 and calls == []
    assert "loopback" in capsys.readouterr().err


def test_main_refuses_non_staging_database(tmp_path, capsys):
    calls = []
    code = ui_main.main([], settings_obj=settings(tmp_path, db_name="hermes_affiliate"),
                        run=lambda *a, **k: calls.append(k), open_browser=calls.append)
    assert code == 2 and calls == []
    assert STAGING_DATABASE in capsys.readouterr().err


def test_main_starts_on_loopback_with_token_url(tmp_path, capsys):
    calls = []
    code = ui_main.main(["--no-browser"], settings_obj=settings(tmp_path),
                        run=lambda app, **kwargs: calls.append(kwargs), open_browser=calls.append)
    assert code == 0
    assert calls == [{"host": "127.0.0.1", "port": 8765}]
    out = capsys.readouterr().out
    assert "http://127.0.0.1:8765/?token=" in out and len(out.split("token=")[1].split()[0]) >= 40


def test_launcher_forces_staging_and_passes_arguments(monkeypatch):
    calls = []
    monkeypatch.setattr(ui_main, "main", lambda argv: calls.append(argv) or 0)
    monkeypatch.setattr(sys, "argv", ["hermes_ui.py", "--no-browser"])
    monkeypatch.delenv("DB_NAME", raising=False)
    monkeypatch.chdir(Path.cwd())
    script = Path(__file__).resolve().parents[1] / "scripts" / "hermes_ui.py"

    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(script), run_name="__main__")

    assert exit_info.value.code == 0 and calls == [["--no-browser"]]
    assert os.environ["DB_NAME"] == STAGING_DATABASE
