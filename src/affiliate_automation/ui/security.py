"""Guards for the local UI: loopback binding, access token, Host/Origin checks, CSRF.

The UI is served on 127.0.0.1 only, but any web page open in the browser can
still send requests to localhost, and any local program can connect to the
port. So every request needs:

- a ``Host`` header naming this server (blocks DNS rebinding);
- the per-start access token, given once as ``?token=`` and then kept in an
  HttpOnly, SameSite=Strict cookie;
- for state-changing methods, an ``Origin`` header naming this server and a
  form CSRF token (checked by the route with :func:`UiSecurity.check_csrf`).
"""

import hmac
import ipaddress
import secrets
from dataclasses import dataclass, field

ACCESS_COOKIE = "hermes_ui_token"
SAFE_METHODS = frozenset({"GET", "HEAD"})

SECURITY_HEADERS = {
    "Cache-Control": "no-store",
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    # "same-origin", not "no-referrer": under no-referrer browsers send
    # "Origin: null" on form posts, which the origin check rightly refuses.
    # Cross-origin requests still get no referrer at all.
    "Referrer-Policy": "same-origin",
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
        "img-src data:; form-action 'self'; frame-ancestors 'none'; base-uri 'none'"
    ),
}


class UiStartupError(RuntimeError):
    """The UI refuses to start with an unsafe configuration."""


def is_loopback(host: str) -> bool:
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _same(given: str | None, expected: str) -> bool:
    return bool(given) and hmac.compare_digest(given.encode(), expected.encode())


@dataclass(frozen=True)
class UiSecurity:
    access_token: str
    csrf_token: str
    allowed_hosts: frozenset[str] = field(default_factory=frozenset)
    allowed_origins: frozenset[str] = field(default_factory=frozenset)

    @classmethod
    def for_server(cls, host: str, port: int) -> "UiSecurity":
        if not is_loopback(host):
            raise UiStartupError(f"Host {host!r} is not a loopback address; the UI only runs on 127.0.0.1.")
        hosts = frozenset({f"{host}:{port}", f"localhost:{port}"})
        return cls(
            access_token=secrets.token_urlsafe(32),
            csrf_token=secrets.token_urlsafe(32),
            allowed_hosts=hosts,
            allowed_origins=frozenset(f"http://{name}" for name in hosts),
        )

    def host_allowed(self, host_header: str | None) -> bool:
        return (host_header or "").lower() in self.allowed_hosts

    def origin_allowed(self, origin_header: str | None) -> bool:
        return (origin_header or "").lower() in self.allowed_origins

    def token_valid(self, token: str | None) -> bool:
        return _same(token, self.access_token)

    def check_csrf(self, token: str | None) -> bool:
        return _same(token, self.csrf_token)
