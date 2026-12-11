"""FastAPI app for the local UI. Stage 1: read-only overview.

No route calls Meta or changes ads; there is no execute route at all.
"""

import logging
from datetime import datetime
from urllib.parse import urlencode

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response

from src.affiliate_automation.analytics.performance import AnalyticsInputError
from src.affiliate_automation.analytics.report import ReportExecutionError, ReportSafetyError
from src.affiliate_automation.ui import pages
from src.affiliate_automation.ui.backend import Backend
from src.affiliate_automation.ui.security import ACCESS_COOKIE, SAFE_METHODS, SECURITY_HEADERS, UiSecurity

logger = logging.getLogger(__name__)


def _now_text() -> str:
    return datetime.now().strftime("%d-%m-%Y %H:%M")


def _page(title: str, message: str, status_code: int) -> HTMLResponse:
    return HTMLResponse(pages.render_message(title, message, generated_at=_now_text()), status_code=status_code)


def create_app(*, backend: Backend, security: UiSecurity) -> FastAPI:
    app = FastAPI(title="Hermes UI", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def guard(request: Request, call_next):
        response = await _guard(request, call_next, security)
        for name, value in SECURITY_HEADERS.items():
            response.headers[name] = value
        return response

    @app.get("/", response_class=HTMLResponse)
    def overview():
        try:
            data = backend.overview()
        except (ReportSafetyError, ReportExecutionError, AnalyticsInputError) as exc:
            # These messages are written to be safe to show.
            return _page("Tidak bisa membaca data", str(exc), 503)
        except Exception:
            logger.exception("Overview failed", extra={"event": "ui_overview_failed"})
            return _page("Terjadi kesalahan", "Ringkasan gagal dibuat; lihat log aplikasi.", 500)
        return HTMLResponse(pages.render_overview(data, generated_at=_now_text()))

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
