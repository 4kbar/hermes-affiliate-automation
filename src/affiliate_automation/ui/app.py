"""FastAPI app for the local UI.

Read pages: overview, campaigns, approvals, budget, kill switch. Write forms
(propose, decide, record budget, engage kill switch) need the CSRF token and
call the same Phase 5 engine functions as the CLI. Approvals and budgets run
as a rolled-back preview first and are committed only on confirmation.
No route calls Meta or changes ads; there is no execute route at all.
"""

import logging
from datetime import date, datetime, timedelta
from typing import Callable
from urllib.parse import parse_qs, urlencode

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from starlette.concurrency import run_in_threadpool

from src.affiliate_automation.analytics.performance import AnalyticsInputError
from src.affiliate_automation.analytics.profit import ATTRIBUTION_MODES
from src.affiliate_automation.analytics.report import ReportExecutionError, ReportSafetyError
from src.affiliate_automation.services.ads_control.engine import ALL_STATUSES, ApprovalError
from src.affiliate_automation.services.ads_control.kill_switch import KillSwitchError
from src.affiliate_automation.services.ads_control.policy import PolicyViolation
from src.affiliate_automation.services.ingest_cli import IngestionExecutionError, IngestionSafetyError
from src.affiliate_automation.ui import pages, pages_campaigns, pages_control
from src.affiliate_automation.ui.backend import Backend
from src.affiliate_automation.ui.security import ACCESS_COOKIE, SAFE_METHODS, SECURITY_HEADERS, UiSecurity

logger = logging.getLogger(__name__)

ACTOR_COOKIE = "hermes_ui_actor"
MAX_FORM_BYTES = 16 * 1024
MAX_PERIOD_DAYS = 92
DEFAULT_PERIOD_DAYS = 7
# Messages of these errors are written to be safe to show.
READ_ERRORS = (ReportSafetyError, ReportExecutionError, AnalyticsInputError)
RULE_ERRORS = (ApprovalError, PolicyViolation, KillSwitchError)
WRITE_ERRORS = (IngestionSafetyError, IngestionExecutionError)


class BadRequest(ValueError):
    """Invalid input from the browser; the message is shown to the operator."""


def _now_text() -> str:
    return datetime.now().strftime("%d-%m-%Y %H:%M")


def _page(title: str, message: str, status_code: int) -> HTMLResponse:
    return HTMLResponse(pages.render_message(title, message, generated_at=_now_text()), status_code=status_code)


def _safe(render: Callable[[], Response]) -> Response:
    """Run a handler body and turn known failures into a safe page."""
    try:
        return render()
    except BadRequest as exc:
        return _page("Permintaan tidak valid", str(exc), 400)
    except READ_ERRORS + WRITE_ERRORS as exc:
        return _page("Tidak bisa mengakses data", str(exc), 503)
    except Exception:
        logger.exception("UI request failed", extra={"event": "ui_request_failed"})
        return _page("Terjadi kesalahan", "Permintaan gagal diproses; lihat log aplikasi.", 500)


def parse_period(params, today: date) -> dict:
    """Period filter: ``days`` (7/14/30) ending yesterday, or ``start``/``end`` dates."""
    attribution = params.get("attribution") or "sub_id"
    if attribution not in ATTRIBUTION_MODES:
        raise BadRequest("Atribusi tidak dikenal.")
    start_text, end_text = (params.get("start") or "").strip(), (params.get("end") or "").strip()
    if start_text or end_text:
        try:
            start, end = date.fromisoformat(start_text), date.fromisoformat(end_text)
        except ValueError:
            raise BadRequest("Isi kedua tanggal dengan format YYYY-MM-DD.") from None
        if start > end:
            raise BadRequest("Tanggal awal harus sebelum atau sama dengan tanggal akhir.")
        if (end - start).days + 1 > MAX_PERIOD_DAYS:
            raise BadRequest(f"Periode maksimal {MAX_PERIOD_DAYS} hari.")
        return {"start_date": start, "end_date": end, "days": (end - start).days + 1,
                "start": start.isoformat(), "end": end.isoformat(), "attribution": attribution}
    try:
        days = int(params.get("days") or DEFAULT_PERIOD_DAYS)
    except ValueError:
        raise BadRequest("Periode tidak valid.") from None
    if days not in pages_campaigns.PERIOD_CHOICES:
        raise BadRequest("Periode tidak valid.")
    end = today - timedelta(days=1)
    return {"start_date": end - timedelta(days=days - 1), "end_date": end, "days": days,
            "start": None, "end": None, "attribution": attribution}


async def read_form(request: Request) -> dict[str, str]:
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type != "application/x-www-form-urlencoded":
        raise BadRequest("Form tidak dikenal.")
    body = await request.body()
    if len(body) > MAX_FORM_BYTES:
        raise BadRequest("Form terlalu besar.")
    try:
        parsed = parse_qs(body.decode("utf-8"), keep_blank_values=True, max_num_fields=50)
    except (UnicodeDecodeError, ValueError):
        raise BadRequest("Form tidak dapat dibaca.") from None
    return {key: values[0].strip() for key, values in parsed.items()}


def _remember_actor(response: Response, actor: str) -> Response:
    response.set_cookie(ACTOR_COOKIE, actor[:100], httponly=True, samesite="strict", path="/",
                        max_age=365 * 24 * 3600)
    return response


def _positive_id(value: str) -> int:
    if not value.isdigit() or int(value) < 1:
        raise BadRequest("ID tidak valid.")
    return int(value)


def create_app(*, backend: Backend, security: UiSecurity) -> FastAPI:
    app = FastAPI(title="Hermes UI", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        response = await _guard(request, call_next, security)
        for name, value in SECURITY_HEADERS.items():
            response.headers[name] = value
        return response

    def html(body: str, status_code: int = 200) -> HTMLResponse:
        return HTMLResponse(body, status_code=status_code)

    def actor_of(request: Request) -> str | None:
        return request.cookies.get(ACTOR_COOKIE)

    def check_csrf(form: dict) -> None:
        if not security.check_csrf(form.get("csrf")):
            raise BadRequest("Token form kedaluwarsa. Muat ulang halaman lalu coba lagi.")

    # -- overview -----------------------------------------------------------------------

    @app.get("/", response_class=HTMLResponse)
    def overview():
        return _safe(lambda: html(pages.render_overview(backend.overview(), generated_at=_now_text())))

    # -- campaigns ----------------------------------------------------------------------

    @app.get("/campaigns", response_class=HTMLResponse)
    def campaigns(request: Request):
        def render():
            filters = parse_period(request.query_params, backend.today())
            data = backend.campaigns(filters["start_date"], filters["end_date"], filters["attribution"])
            return html(pages_campaigns.render_campaigns(
                data, filters=filters, kill_switch=backend.kill_switch.status(), generated_at=_now_text()))
        return _safe(render)

    @app.get("/campaigns/{meta_campaign_id}", response_class=HTMLResponse)
    def campaign_detail(meta_campaign_id: str, request: Request):
        def render():
            if not meta_campaign_id.isdigit():
                raise BadRequest("ID kampanye Meta harus angka.")
            filters = parse_period(request.query_params, backend.today())
            data = backend.campaign_detail(meta_campaign_id, filters["start_date"], filters["end_date"],
                                           filters["attribution"])
            if data is None:
                return _page("Kampanye tidak ditemukan", f"Kampanye {meta_campaign_id} belum ada di staging.", 404)
            return html(pages_campaigns.render_campaign_detail(
                data, filters=filters, kill_switch=backend.kill_switch.status(), generated_at=_now_text()))
        return _safe(render)

    # -- approvals ------------------------------------------------------------------------

    @app.get("/approvals", response_class=HTMLResponse)
    def approvals(request: Request):
        def render():
            status = request.query_params.get("status") or None
            if status is not None and status not in ALL_STATUSES:
                raise BadRequest("Status tidak dikenal.")
            return html(pages_control.render_approvals(
                backend.approvals(status), status=status, kill_switch=backend.kill_switch.status(),
                generated_at=_now_text()))
        return _safe(render)

    def propose_form(values: dict, error: str | None = None, status_code: int = 200) -> HTMLResponse:
        return html(pages_control.render_propose_form(
            backend.campaign_choices(), values, csrf=security.csrf_token, error=error,
            kill_switch=backend.kill_switch.status(), generated_at=_now_text()), status_code)

    @app.get("/approvals/new", response_class=HTMLResponse)
    def approval_new(request: Request):
        params = request.query_params
        values = {"campaign_id": params.get("campaign"), "action": params.get("action"),
                  "actor": actor_of(request)}
        return _safe(lambda: propose_form(values))

    @app.post("/approvals/new", response_class=HTMLResponse)
    async def approval_propose(request: Request):
        try:
            form = await read_form(request)
            check_csrf(form)
        except BadRequest as exc:
            return _page("Permintaan tidak valid", str(exc), 400)
        values = {name: form.get(name, "") for name in ("action", "campaign_id", "new_budget", "reason", "actor")}
        commit = form.get("step") == "confirm"

        def run():
            try:  # the engine rejects unknown actions and every policy violation
                result = backend.propose(action=values["action"], meta_campaign_id=values["campaign_id"],
                                         reason=values["reason"], actor=values["actor"],
                                         new_budget=values["new_budget"], commit=commit)
            except RULE_ERRORS as exc:
                return propose_form(values, str(exc), 400)
            if commit:
                response = RedirectResponse(f"/approvals/{result['id']}?done=proposed", status_code=303)
                return _remember_actor(response, values["actor"])
            return html(pages_control.render_propose_preview(
                result, values, csrf=security.csrf_token, kill_switch=backend.kill_switch.status(),
                generated_at=_now_text()))
        return await run_in_threadpool(_safe, run)

    def approval_page(request: Request, request_id: int, *, error: str | None = None, done: str | None = None,
                      actor: str | None = None, status_code: int = 200) -> Response:
        data = backend.approval(request_id)
        if data is None:
            return _page("Permintaan tidak ditemukan", f"Permintaan #{request_id} tidak ada.", 404)
        return html(pages_control.render_approval(
            data, csrf=security.csrf_token, actor=actor or actor_of(request), done=done, error=error,
            kill_switch=backend.kill_switch.status(), generated_at=_now_text()), status_code)

    @app.get("/approvals/{request_id}", response_class=HTMLResponse)
    def approval_detail(request_id: str, request: Request):
        return _safe(lambda: approval_page(request, _positive_id(request_id),
                                           done=request.query_params.get("done")))

    @app.post("/approvals/{request_id}/decide", response_class=HTMLResponse)
    async def approval_decide(request_id: str, request: Request):
        try:
            number = _positive_id(request_id)
            form = await read_form(request)
            check_csrf(form)
        except BadRequest as exc:
            return _page("Permintaan tidak valid", str(exc), 400)
        decision, actor, note = form.get("decision", ""), form.get("actor", ""), form.get("note") or None
        commit = form.get("step") == "confirm"

        def run():
            try:  # the backend rejects unknown decisions
                result = backend.decide(number, decision, actor=actor, note=note, commit=commit)
            except RULE_ERRORS as exc:
                return approval_page(request, number, error=str(exc), actor=actor, status_code=400)
            if commit:
                done = decision if result["status"] != "expired" else None
                target = f"/approvals/{number}" + (f"?{urlencode({'done': done})}" if done else "")
                return _remember_actor(RedirectResponse(target, status_code=303), actor)
            data = backend.approval(number)
            return html(pages_control.render_decision_preview(
                data, result, decision=decision, actor=actor, note=note, csrf=security.csrf_token,
                kill_switch=backend.kill_switch.status(), generated_at=_now_text()))
        return await run_in_threadpool(_safe, run)

    # -- budget -------------------------------------------------------------------------------

    def budget_page(values: dict, *, error: str | None = None, done: str | None = None,
                    status_code: int = 200) -> HTMLResponse:
        return html(pages_control.render_budget(
            backend.budget(), backend.policy, backend.campaign_choices(), values, csrf=security.csrf_token,
            error=error, done=done, kill_switch=backend.kill_switch.status(), generated_at=_now_text()),
            status_code)

    @app.get("/budget", response_class=HTMLResponse)
    def budget(request: Request):
        values = {"campaign_id": request.query_params.get("campaign"), "actor": actor_of(request)}
        return _safe(lambda: budget_page(values, done=request.query_params.get("done")))

    @app.post("/budget/record", response_class=HTMLResponse)
    async def budget_record(request: Request):
        try:
            form = await read_form(request)
            check_csrf(form)
        except BadRequest as exc:
            return _page("Permintaan tidak valid", str(exc), 400)
        values = {name: form.get(name, "") for name in ("campaign_id", "daily_budget", "actor")}
        commit = form.get("step") == "confirm"

        def run():
            try:
                result = backend.record_budget(meta_campaign_id=values["campaign_id"],
                                               daily_budget=values["daily_budget"], actor=values["actor"],
                                               commit=commit)
            except RULE_ERRORS as exc:
                return budget_page(values, error=str(exc), status_code=400)
            if commit:
                return _remember_actor(RedirectResponse("/budget?done=budget", status_code=303), values["actor"])
            return html(pages_control.render_budget_preview(
                result, values, csrf=security.csrf_token, kill_switch=backend.kill_switch.status(),
                generated_at=_now_text()))
        return await run_in_threadpool(_safe, run)

    # -- kill switch -----------------------------------------------------------------------------

    def kill_switch_page(request: Request, *, error: str | None = None, status_code: int = 200) -> HTMLResponse:
        params = request.query_params
        return html(pages_control.render_kill_switch(
            backend.kill_switch.status(), csrf=security.csrf_token, actor=actor_of(request), error=error,
            done=params.get("done"), audit=params.get("audit"), generated_at=_now_text()), status_code)

    @app.get("/kill-switch", response_class=HTMLResponse)
    def kill_switch(request: Request):
        return _safe(lambda: kill_switch_page(request))

    @app.post("/kill-switch/engage", response_class=HTMLResponse)
    async def kill_switch_engage(request: Request):
        try:
            form = await read_form(request)
            check_csrf(form)
        except BadRequest as exc:
            return _page("Permintaan tidak valid", str(exc), 400)
        actor, reason = form.get("actor", ""), form.get("reason", "")

        def run():
            try:
                state = backend.engage_kill_switch(actor=actor, reason=reason)
            except RULE_ERRORS as exc:
                return kill_switch_page(request, error=str(exc), status_code=400)
            query = {"done": "kill"} | ({"audit": "not-recorded"} if state["audit"] != "recorded" else {})
            return _remember_actor(RedirectResponse(f"/kill-switch?{urlencode(query)}", status_code=303), actor)
        return await run_in_threadpool(_safe, run)

    return app


async def _guard(request: Request, call_next, security: UiSecurity) -> Response:
    if not security.host_allowed(request.headers.get("host")):
        return _page("Host ditolak", "Buka UI lewat alamat 127.0.0.1 yang dicetak launcher.", 400)

    token = request.query_params.get("token")
    if token is not None:
        if request.method not in SAFE_METHODS or not security.token_valid(token):
            return _page("Akses ditolak", "Token tidak valid. Buka URL terbaru yang dicetak launcher.", 401)
        # Move the token into a cookie and drop it from the address bar.
        rest = [(key, value) for key, value in request.query_params.multi_items() if key != "token"]
        target = request.url.path + (f"?{urlencode(rest)}" if rest else "")
        response = RedirectResponse(target, status_code=303)
        response.set_cookie(ACCESS_COOKIE, security.access_token, httponly=True, samesite="strict", path="/")
        return response

    if not security.token_valid(request.cookies.get(ACCESS_COOKIE)):
        return _page("Akses ditolak", "Buka UI lewat URL bertoken yang dicetak launcher.", 401)

    if request.method not in SAFE_METHODS and not security.origin_allowed(request.headers.get("origin")):
        return _page("Permintaan ditolak", "Asal permintaan tidak dikenal.", 403)

    return await call_next(request)
