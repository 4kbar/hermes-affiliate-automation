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
    ApprovalAuditLog,
    ApprovalRequest,
    Base,
)
from src.affiliate_automation.ui.campaigns import campaign_effectiveness, roas_band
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
        paused = AdCampaign(meta_campaign_id="120002", campaign_name="Cadangan", status="PAUSED",
                            daily_budget=Decimal("20000"), currency="IDR")
        db.add_all([campaign, paused])
        db.flush()
        for day in (D1, D2, D3):
            db.add(AdPerformance(campaign_id=campaign.id, report_date=day, spend=Decimal("50000"),
                                 impressions=1000, clicks=40))
        db.add_all([
            AffiliateCommission(order_ref=f"A{index}", product_id=product.id, order_date=day,
                                commission_status="Selesai", estimated_commission=Decimal("20000"),
                                validated_commission=Decimal("20000"), sub_ids="metapilot1")
            for index, day in enumerate((D1, D2, D3))
        ])
        db.add_all([
            ApprovalRequest(campaign_id=campaign.id, action="set_daily_budget", status="pending",
                            reason="Naikkan <script>alert(1)</script> budget", old_budget=Decimal("50000"),
                            new_budget=Decimal("45000"),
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


def session_writer(session):
    """Stand-in for execute_ingestion: one transaction, committed only when asked."""
    def write(job, commit):
        try:
            result = job(session)
        except BaseException:
            session.rollback()
            raise
        session.commit() if commit else session.rollback()
        return result
    return write


def backend(session, tmp_path, **overrides) -> Backend:
    return Backend(settings(tmp_path, **overrides), reader=lambda job: job(session),
                   writer=session_writer(session), today=lambda: TODAY, clock=lambda: NOW)


def client(app_backend: Backend, *, authed: bool = True) -> TestClient:
    test_client = TestClient(create_app(backend=app_backend, security=SECURITY))
    if authed:
        test_client.cookies.set(ACCESS_COOKIE, TOKEN)
    return test_client


def write_pilot(tmp_path: Path, **overrides) -> None:
    values = dict(
        shop_product_id="900", meta_campaign_id="120001", sub_id="metapilot1",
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
    # no-referrer would make browsers post "Origin: null", which the guard refuses.
    assert response.headers["referrer-policy"] == "same-origin"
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



# -- campaigns (stage 2) ----------------------------------------------------------------


def campaigns_table(page: str) -> str:
    return page.split("<h2>Efektivitas per kampanye</h2>")[1].split("</section>")[0]


def test_campaigns_page_shows_effectiveness_per_campaign(session, tmp_path):
    page = client(backend(session, tmp_path)).get("/campaigns").text
    table = campaigns_table(page)

    assert "2026-11-27 s/d 2026-12-03 · atribusi sub_id" in page
    assert "Pilot &lt;b&gt;masker&lt;/b&gt;" in table and "<b>masker</b>" not in page
    assert "Rp 150.000" in table and "Rp 60.000" in table and "-Rp 90.000" in table
    assert "0,40" in table and "▲ di bawah stop" in table and "Stop" in table
    assert "4,00%" in table  # 120 clicks / 3000 impressions
    assert "Cadangan" not in table  # paused and no spend in the period
    assert 'href="/campaigns/120001?days=7&amp;attribution=sub_id"' in table


def test_campaigns_page_marks_the_pilot_threshold(session, tmp_path):
    write_pilot(tmp_path)
    page = client(backend(session, tmp_path)).get("/campaigns").text
    assert '<span class="pill">PILOT</span>' in campaigns_table(page)
    assert "Kampanye pilot memakai stop &lt; 1,20" in page


def test_campaigns_custom_period(session, tmp_path):
    page = client(backend(session, tmp_path)).get("/campaigns?start=2026-12-02&end=2026-12-03").text
    assert "2026-12-02 s/d 2026-12-03" in page and "Rp 100.000" in campaigns_table(page)
    assert 'value="2026-12-02"' in page


@pytest.mark.parametrize("query", [
    "start=2026-12-03&end=2026-12-01", "start=2026-12-01", "start=kemarin&end=2026-12-01",
    "start=2026-01-01&end=2026-12-01", "days=5", "days=x", "attribution=klik",
])
def test_campaigns_rejects_bad_filters(session, tmp_path, query):
    response = client(backend(session, tmp_path)).get(f"/campaigns?{query}")
    assert response.status_code == 400


def test_unmapped_campaign_shows_spend_only(session, tmp_path):
    other = AdCampaign(meta_campaign_id="130001", campaign_name="Tanpa produk", status="ACTIVE", currency="IDR")
    session.add(other)
    session.flush()
    session.add(AdPerformance(campaign_id=other.id, report_date=D2, spend=Decimal("25000"),
                              impressions=500, clicks=10))
    session.commit()

    data = backend(session, tmp_path).campaigns(D1, D3, "sub_id")
    row = next(item for item in data["campaigns"] if item["meta_campaign_id"] == "130001")
    assert row["attribution"] == "unmapped" and row["revenue"] is None and row["roas_band"] is None
    assert data["totals"]["spend"] == Decimal("175000") and data["totals"]["revenue"] == Decimal("60000")
    table = campaigns_table(client(backend(session, tmp_path)).get("/campaigns").text)
    assert "belum dipetakan ke produk" in table


def test_campaign_numbers_match_the_profit_engine(session):
    data = campaign_effectiveness(session, D1, D3)
    row = data["campaigns"][0]
    assert (row["spend"], row["revenue"], row["orders"]) == (Decimal("150000"), Decimal("60000"), 3)
    assert row["roas"] == Decimal("0.4") and row["recommendation"]["decision"] == "stop"
    assert row["stop_roas"] == Decimal("1.0")
    pilot_view = campaign_effectiveness(session, D1, D3, pilot_campaign_id="120001",
                                        pilot_stop_roas=Decimal("1.2"))
    assert pilot_view["campaigns"][0]["stop_roas"] == Decimal("1.2")


def test_roas_band_edges():
    bands = dict(stop_below=Decimal("1.2"), scale_at=Decimal("1.5"))
    assert roas_band(None, **bands) is None
    assert roas_band(Decimal("1.19"), **bands) == "below_stop"
    assert roas_band(Decimal("1.2"), **bands) == "between"
    assert roas_band(Decimal("1.5"), **bands) == "scale"


def test_campaign_detail_page(session, tmp_path):
    page = client(backend(session, tmp_path)).get("/campaigns/120001?days=14").text
    assert "Pilot &lt;b&gt;masker&lt;/b&gt;" in page and "2026-11-20 s/d 2026-12-03" in page
    assert "data-line-chart" in page and "Komisi kampanye" in page
    assert page.count("<tr><td>2026-1") >= 14  # one row per day
    assert "Belum ada pencatatan budget." in page
    history = page.split("<h2>Riwayat approval</h2>")[1]
    assert all(f'href="/approvals/{number}"' in history for number in (1, 2, 3))
    assert 'href="/approvals/new?campaign=120001&amp;action=pause_campaign"' in page
    assert "<script>alert(1)</script>" not in page


def test_campaign_detail_without_spend_and_unknown_ids(session, tmp_path):
    test_client = client(backend(session, tmp_path))
    page = test_client.get("/campaigns/120002").text
    assert "Cadangan" in page and "Belum ada spend pada periode ini." in page
    assert "Komisi tidak bisa diatribusikan" in page
    assert test_client.get("/campaigns/999999").status_code == 404
    assert test_client.get("/campaigns/abc").status_code == 400


# -- approvals (stage 3) -------------------------------------------------------------------


def post(test_client, url, data, **kwargs):
    return test_client.post(url, data=data, headers={"origin": "http://testserver"}, follow_redirects=False,
                            **kwargs)


def request_row(session, request_id):
    session.expire_all()
    return session.get(ApprovalRequest, request_id)


def audit_events(session):
    session.expire_all()
    return [(row.approval_request_id, row.event_type, row.actor) for row in session.query(ApprovalAuditLog)]


def test_approvals_list_and_filter(session, tmp_path):
    test_client = client(backend(session, tmp_path))
    page = test_client.get("/approvals").text
    assert all(f'href="/approvals/{number}"' in page for number in (1, 2, 3))
    pending = test_client.get("/approvals?status=pending").text
    assert 'href="/approvals/1"' in pending and 'href="/approvals/2"' not in pending
    assert test_client.get("/approvals?status=bogus").status_code == 400


def test_approval_detail_offers_actions_only_when_open(session, tmp_path):
    test_client = client(backend(session, tmp_path))
    page = test_client.get("/approvals/1").text
    assert "Rp 50.000 → Rp 45.000" in page and 'name="csrf" value="test-csrf-token"' in page
    assert 'value="approve"' in page and "&lt;script&gt;" in page
    closed = test_client.get("/approvals/3").text
    assert "sudah ditutup" in closed and 'value="approve"' not in closed
    approved = test_client.get("/approvals/2").text
    assert 'value="approve"' not in approved and 'value="reject"' in approved and "Ads Manager" in approved
    assert test_client.get("/approvals/999").status_code == 404
    assert test_client.get("/approvals/abc").status_code == 400


def test_decision_preview_changes_nothing(session, tmp_path):
    response = post(client(backend(session, tmp_path)), "/approvals/1/decide",
                    {"csrf": CSRF, "step": "preview", "decision": "approve", "actor": "akbar", "note": "ok"})
    assert response.status_code == 200
    assert "Konfirmasi setujui" in response.text and "Status akan berubah menjadi <b>Disetujui</b>" in response.text
    assert request_row(session, 1).status == "pending" and audit_events(session) == []


def test_decision_confirm_commits_with_audit(session, tmp_path):
    test_client = client(backend(session, tmp_path))
    response = post(test_client, "/approvals/1/decide",
                    {"csrf": CSRF, "step": "confirm", "decision": "approve", "actor": "akbar", "note": "ok"})
    assert response.status_code == 303 and response.headers["location"] == "/approvals/1?done=approve"
    assert "hermes_ui_actor=akbar" in response.headers["set-cookie"]
    row = request_row(session, 1)
    assert (row.status, row.approved_by) == ("approved", "akbar")
    assert audit_events(session) == [(1, "approved", "akbar")]
    page = test_client.get("/approvals/1?done=approve").text
    assert "Permintaan disetujui" in page and 'value="akbar"' in page


@pytest.mark.parametrize("csrf", [None, "", "wrong"])
def test_decision_needs_csrf(session, tmp_path, csrf):
    data = {"step": "confirm", "decision": "approve", "actor": "akbar"}
    if csrf is not None:
        data["csrf"] = csrf
    response = post(client(backend(session, tmp_path)), "/approvals/1/decide", data)
    assert response.status_code == 400 and request_row(session, 1).status == "pending"


def test_decision_refuses_system_actor_and_unknown_decision(session, tmp_path):
    test_client = client(backend(session, tmp_path))
    response = post(test_client, "/approvals/1/decide",
                    {"csrf": CSRF, "step": "confirm", "decision": "approve", "actor": "hermes"})
    assert response.status_code == 400 and "system actor" in response.text
    for decision in ("execute", "_actor", "list_requests"):
        response = post(test_client, "/approvals/1/decide",
                        {"csrf": CSRF, "step": "confirm", "decision": decision, "actor": "akbar"})
        assert response.status_code == 400 and "Unknown decision" in response.text
    assert request_row(session, 1).status == "pending" and audit_events(session) == []


def test_overdue_request_is_expired_instead(session, tmp_path):
    test_client = client(backend(session, tmp_path))
    form = {"csrf": CSRF, "decision": "reject", "actor": "akbar"}
    preview = post(test_client, "/approvals/2/decide", form | {"step": "preview"})
    assert "lewat tenggat" in preview.text and request_row(session, 2).status == "approved"
    confirm = post(test_client, "/approvals/2/decide", form | {"step": "confirm"})
    assert confirm.headers["location"] == "/approvals/2"
    assert request_row(session, 2).status == "expired"


def test_propose_preview_then_confirm(session, tmp_path):
    test_client = client(backend(session, tmp_path))
    form_page = test_client.get("/approvals/new?campaign=120002&action=set_daily_budget").text
    assert '<option value="120002" selected>' in form_page
    assert '<option value="set_daily_budget" selected>' in form_page
    values = {"csrf": CSRF, "action": "set_daily_budget", "campaign_id": "120002", "new_budget": "22000",
              "reason": "Naikkan sedikit untuk uji", "actor": "akbar"}

    preview = post(test_client, "/approvals/new", values | {"step": "preview"})
    assert preview.status_code == 200 and "Konfirmasi ajukan" in preview.text
    assert "Rp 20.000 → Rp 22.000" in preview.text
    assert session.query(ApprovalRequest).count() == 3

    confirm = post(test_client, "/approvals/new", values | {"step": "confirm"})
    assert confirm.status_code == 303 and confirm.headers["location"] == "/approvals/4?done=proposed"
    row = request_row(session, 4)
    assert (row.status, row.requested_by, row.new_budget) == ("pending", "akbar", Decimal("22000"))
    assert (4, "proposed", "akbar") in audit_events(session)


@pytest.mark.parametrize("changes, message", [
    ({"new_budget": "30000"}, "Increase exceeds 20%"),
    ({"action": "pause_campaign", "new_budget": ""}, "already paused"),
    ({"reason": "pendek"}, "at least 10 characters"),
    ({"campaign_id": "120001", "new_budget": "40000"}, "already has an open request"),
    ({"actor": "bot"}, "system actor"),
])
def test_propose_shows_policy_violations(session, tmp_path, changes, message):
    values = {"csrf": CSRF, "step": "confirm", "action": "set_daily_budget", "campaign_id": "120002",
              "new_budget": "22000", "reason": "Naikkan sedikit untuk uji", "actor": "akbar"} | changes
    response = post(client(backend(session, tmp_path)), "/approvals/new", values)
    assert response.status_code == 400 and message in response.text
    assert 'name="reason"' in response.text  # the form is shown again
    assert session.query(ApprovalRequest).count() == 3


def test_propose_rejects_unknown_action(session, tmp_path):
    response = post(client(backend(session, tmp_path)), "/approvals/new",
                    {"csrf": CSRF, "step": "confirm", "action": "delete_campaign", "campaign_id": "120002",
                     "reason": "Hapus kampanye lama", "actor": "akbar"})
    assert response.status_code == 400 and "Unsupported action" in response.text
    assert session.query(ApprovalRequest).count() == 3


def test_deleted_campaigns_are_not_offered(session, tmp_path):
    session.add(AdCampaign(meta_campaign_id="140001", campaign_name="Lama", status="DELETED", currency="IDR"))
    session.commit()
    test_client = client(backend(session, tmp_path))
    assert 'value="140001"' not in test_client.get("/approvals/new").text
    assert "140001" not in test_client.get("/budget").text


def test_there_is_no_execute_route(session, tmp_path):
    test_client = client(backend(session, tmp_path))
    response = post(test_client, "/approvals/2/execute", {"csrf": CSRF, "actor": "akbar"})
    assert response.status_code in (404, 405)
    sources = (Path(__file__).resolve().parents[1] / "src" / "affiliate_automation" / "ui").glob("*.py")
    assert not any("executor" in path.read_text(encoding="utf-8") or "control.execute" in
                   path.read_text(encoding="utf-8") for path in sources)


@pytest.mark.parametrize("kwargs, message", [
    ({"json": {"csrf": CSRF}}, "Form tidak dikenal."),
    ({"content": f"csrf={CSRF}&note=".encode() + b"x" * 20000,
      "headers": {"content-type": "application/x-www-form-urlencoded"}}, "Form terlalu besar."),
])
def test_unusual_form_bodies_are_refused(session, tmp_path, kwargs, message):
    headers = {"origin": "http://testserver"} | kwargs.pop("headers", {})
    response = client(backend(session, tmp_path)).post("/approvals/1/decide", headers=headers, **kwargs)
    assert response.status_code == 400 and message in response.text


def test_real_writer_refuses_non_staging_engine(session, tmp_path):
    app_backend = Backend(settings(tmp_path), engine_obj=create_engine("sqlite://"),
                          reader=lambda job: job(session), today=lambda: TODAY, clock=lambda: NOW)
    response = post(client(app_backend), "/approvals/1/decide",
                    {"csrf": CSRF, "step": "preview", "decision": "approve", "actor": "akbar"})
    assert response.status_code == 503 and "staging" in response.text


# -- budget and kill switch (stage 4) ------------------------------------------------------------


def test_budget_page_shows_campaigns_and_policy(session, tmp_path):
    page = client(backend(session, tmp_path)).get("/budget?campaign=120002").text
    assert "Cadangan" in page and "Rp 20.000" in page
    assert "Budget aktif akun" in page and "batas akun Rp 50.000/hari" in page and "MELEBIHI" not in page
    assert "Kenaikan maks" in page and "24 jam" in page
    assert '<option value="120002" selected>' in page


def test_budget_record_preview_then_confirm(session, tmp_path):
    test_client = client(backend(session, tmp_path))
    values = {"csrf": CSRF, "campaign_id": "120001", "daily_budget": "45000", "actor": "akbar"}

    preview = post(test_client, "/budget/record", values | {"step": "preview"})
    assert preview.status_code == 200 and "Konfirmasi catat" in preview.text
    session.expire_all()
    assert session.query(AdCampaign).filter_by(meta_campaign_id="120001").one().daily_budget == Decimal("50000")

    confirm = post(test_client, "/budget/record", values | {"step": "confirm"})
    assert confirm.status_code == 303 and confirm.headers["location"] == "/budget?done=budget"
    session.expire_all()
    assert session.query(AdCampaign).filter_by(meta_campaign_id="120001").one().daily_budget == Decimal("45000")
    assert (None, "campaign_budget_recorded", "akbar") in audit_events(session)
    detail = test_client.get("/campaigns/120001").text.split("<h2>Riwayat budget tercatat</h2>")[1]
    assert "Rp 45.000" in detail and "Rp 50.000" in detail and "akbar" in detail
    other = test_client.get("/campaigns/120002").text.split("<h2>Riwayat budget tercatat</h2>")[1]
    assert "Belum ada pencatatan budget." in other


@pytest.mark.parametrize("changes, message", [
    ({"daily_budget": "abc"}, "Budget must be a number."),
    ({"daily_budget": "-5"}, "positive"),
    ({"campaign_id": "999"}, "not in the database"),
    ({"actor": "cron"}, "system actor"),
])
def test_budget_record_shows_errors(session, tmp_path, changes, message):
    values = {"csrf": CSRF, "step": "confirm", "campaign_id": "120001", "daily_budget": "45000",
              "actor": "akbar"} | changes
    response = post(client(backend(session, tmp_path)), "/budget/record", values)
    assert response.status_code == 400 and message in response.text
    assert audit_events(session) == []


def test_kill_switch_page_when_engaged_hides_the_form(session, tmp_path):
    page = client(backend(session, tmp_path)).get("/kill-switch").text
    assert "Kill switch sudah aktif." in page and "kill-switch release" in page
    assert 'action="/kill-switch/engage"' not in page


def test_engage_kill_switch(session, tmp_path):
    release_kill_switch(tmp_path)
    test_client = client(backend(session, tmp_path))
    assert 'action="/kill-switch/engage"' in test_client.get("/kill-switch").text

    response = post(test_client, "/kill-switch/engage", {"csrf": CSRF, "actor": "akbar", "reason": "ROAS anjlok"})

    assert response.status_code == 303 and response.headers["location"] == "/kill-switch?done=kill"
    state = json.loads((tmp_path / "kill_switch.json").read_text(encoding="utf-8"))
    assert (state["engaged"], state["changed_by"], state["reason"]) == (True, "akbar", "ROAS anjlok")
    assert (None, "kill_switch_engaged", "akbar") in audit_events(session)
    assert "Kill switch AKTIF" in test_client.get("/kill-switch?done=kill").text


@pytest.mark.parametrize("form, message", [
    ({"actor": "akbar", "reason": "x"}, "at least 5 characters"),
    ({"actor": "system", "reason": "ROAS anjlok"}, "system actor"),
    ({"actor": "", "reason": "ROAS anjlok"}, "actor name is required"),
])
def test_engage_kill_switch_validates_first(session, tmp_path, form, message):
    release_kill_switch(tmp_path)
    response = post(client(backend(session, tmp_path)), "/kill-switch/engage", {"csrf": CSRF} | form)
    assert response.status_code == 400 and message in response.text
    assert json.loads((tmp_path / "kill_switch.json").read_text(encoding="utf-8"))["engaged"] is False


def test_engage_kill_switch_needs_csrf(session, tmp_path):
    release_kill_switch(tmp_path)
    response = post(client(backend(session, tmp_path)), "/kill-switch/engage",
                    {"actor": "akbar", "reason": "ROAS anjlok"})
    assert response.status_code == 400
    assert json.loads((tmp_path / "kill_switch.json").read_text(encoding="utf-8"))["engaged"] is False


def test_engage_kill_switch_still_stops_when_audit_fails(session, tmp_path):
    release_kill_switch(tmp_path)

    def broken_writer(job, commit):
        raise RuntimeError("database down")

    app_backend = Backend(settings(tmp_path), reader=lambda job: job(session), writer=broken_writer,
                          today=lambda: TODAY, clock=lambda: NOW)
    test_client = client(app_backend)
    response = post(test_client, "/kill-switch/engage", {"csrf": CSRF, "actor": "akbar", "reason": "ROAS anjlok"})
    assert response.headers["location"] == "/kill-switch?done=kill&audit=not-recorded"
    assert json.loads((tmp_path / "kill_switch.json").read_text(encoding="utf-8"))["engaged"] is True
    assert "catatan audit gagal" in test_client.get(response.headers["location"]).text



def test_detail_formats_counts_and_budget_warns_about_unknown_budgets(session, tmp_path):
    other = AdCampaign(meta_campaign_id="130001", campaign_name="Tanpa budget", status="ACTIVE", currency="IDR")
    session.add(other)
    session.query(AdCampaign).filter_by(meta_campaign_id="120002").one().daily_budget = None
    session.commit()
    test_client = client(backend(session, tmp_path))
    assert "120 klik dari 3.000 tayangan" in test_client.get("/campaigns/120001").text
    rows = test_client.get("/budget").text.split("<tbody>")[1].split("</tbody>")[0].split("</tr>")
    unknown = next(row for row in rows if "130001" in row)
    paused = next(row for row in rows if "120002" in row)
    assert "Belum dicatat" in unknown and "Belum dicatat" not in paused


def test_decision_error_keeps_the_typed_name(session, tmp_path):
    response = post(client(backend(session, tmp_path)), "/approvals/3/decide",
                    {"csrf": CSRF, "step": "preview", "decision": "reject", "actor": "budi"})
    assert response.status_code == 400 and "already closed" in response.text
    response = post(client(backend(session, tmp_path)), "/approvals/1/decide",
                    {"csrf": CSRF, "step": "preview", "decision": "approve", "actor": "Hermes"})
    assert response.status_code == 400 and 'value="Hermes"' in response.text



@pytest.mark.parametrize("url, form", [
    ("/approvals/new", {"action": "set_daily_budget", "campaign_id": "120002", "new_budget": "22000",
                        "reason": "Naikkan sedikit untuk uji"}),
    ("/approvals/1/decide", {"decision": "approve"}),
    ("/budget/record", {"campaign_id": "120001", "daily_budget": "45000"}),
    ("/kill-switch/engage", {"reason": "ROAS anjlok"}),
])
def test_every_form_needs_csrf(session, tmp_path, url, form):
    release_kill_switch(tmp_path)
    response = post(client(backend(session, tmp_path)), url,
                    form | {"step": "confirm", "actor": "akbar", "csrf": "stale"})
    assert response.status_code == 400 and "Token form" in response.text
    assert audit_events(session) == [] and session.query(ApprovalRequest).count() == 3
    assert json.loads((tmp_path / "kill_switch.json").read_text(encoding="utf-8"))["engaged"] is False
