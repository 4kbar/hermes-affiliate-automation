"""Start the local UI on 127.0.0.1 (staging only).

    python -m src.affiliate_automation.ui [--port 8765] [--no-browser]

Prints a URL with a fresh access token; only that URL opens the UI.
"""

import argparse
import sys
import threading
import webbrowser
from typing import Any, Callable

from src.affiliate_automation.analytics.report import STAGING_DATABASE
from src.affiliate_automation.ui.app import create_app
from src.affiliate_automation.ui.backend import Backend
from src.affiliate_automation.ui.security import UiSecurity, UiStartupError

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 8765


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Hermes local UI (127.0.0.1, staging only).")
    parser.add_argument("--host", default=DEFAULT_HOST, help="loopback address only")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser")
    return parser


def _run_server(app: Any, *, host: str, port: int) -> None:
    import uvicorn

    # Access logs would print the token URL of the first request.
    uvicorn.run(app, host=host, port=port, access_log=False, log_level="warning")


def main(
    argv: list[str] | None = None,
    *,
    settings_obj: Any | None = None,
    run: Callable[..., None] = _run_server,
    open_browser: Callable[[str], Any] = webbrowser.open,
) -> int:
    arguments = build_parser().parse_args(argv)
    try:
        if settings_obj is None:
            from src.affiliate_automation.config import settings as settings_obj
        if settings_obj.db_name != STAGING_DATABASE:
            raise UiStartupError(f"DB_NAME must be {STAGING_DATABASE}; the UI only reads staging.")
        security = UiSecurity.for_server(arguments.host, arguments.port)
    except UiStartupError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    app = create_app(backend=Backend(settings_obj), security=security)
    url = f"http://{arguments.host}:{arguments.port}/?token={security.access_token}"
    # Flush: when started from a shortcut or a pipe, stdout is block-buffered.
    print(f"Hermes UI: {url}", flush=True)
    print("Tutup dengan Ctrl+C. Token berlaku sampai server dihentikan.", flush=True)
    if not arguments.no_browser:
        threading.Timer(1.0, open_browser, args=(url,)).start()
    run(app, host=arguments.host, port=arguments.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
