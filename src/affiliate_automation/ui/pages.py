"""Server-rendered HTML for the local UI. Every value from data is escaped."""

from datetime import datetime
from html import escape

from src.affiliate_automation.pilot.text import ACTION_TEXT, _ratio
from src.affiliate_automation.reporting.html import _SEVERITY_LABEL, _STYLE
from src.affiliate_automation.reporting.monitoring import _rp, freshness_line

NAV = (
    ("/", "Ringkasan"),
    ("/campaigns", "Kampanye"),
    ("/approvals", "Approval"),
    ("/budget", "Budget"),
    ("/kill-switch", "Kill switch"),
)

ACTION_LABEL = {
    "pause_campaign": "Pause kampanye",
    "resume_campaign": "Resume kampanye",
    "set_daily_budget": "Ubah budget harian",
}
STATUS_LABEL = {
    "pending": "Menunggu", "approved": "Disetujui", "rejected": "Ditolak", "cancelled": "Dibatalkan",
    "expired": "Kedaluwarsa", "executed": "Dieksekusi", "failed": "Gagal", "blocked": "Diblokir",
}
PILOT_ACTION_BADGE = {
    "continue": ("good", "✓ Lanjut"),
    "pause": ("critical", "▲ Pause"),
    "stop": ("critical", "▲ Stop"),
    "evaluate": ("warning", "● Evaluasi"),
}

_UI_STYLE = """
.topbar{display:flex;gap:18px;align-items:center;flex-wrap:wrap;font-size:14px}
.topbar .brand{font-weight:700}
.topbar a{color:var(--text-secondary);text-decoration:none;padding:4px 2px;border-bottom:2px solid transparent}
.topbar a[aria-current=page]{color:var(--text-primary);border-bottom-color:var(--series-1)}
.banner{border-radius:12px;padding:12px 16px;font-size:14px;border:1px solid var(--border)}
.banner.critical{background:var(--critical);color:#fff;border-color:var(--critical)}
.banner.critical a{color:#fff}
.banner.ok{background:var(--surface-1)}
.badge.good{background:var(--good)}
.action{font-size:15px;display:flex;gap:10px;align-items:center;margin:12px 0 4px}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:16px}
.counts{display:flex;gap:24px;flex-wrap:wrap;margin-bottom:10px}
.counts b{font-size:22px;display:block}
.counts span{font-size:12px;color:var(--text-secondary)}
ul.plain{margin:8px 0 0;padding-left:18px;font-size:13px}
.card p{font-size:14px;margin:8px 0 0}
.card p.sub{font-size:13px;margin:0 0 12px}
a{color:var(--series-1)}
form.stack{display:grid;gap:10px;max-width:560px}
form.inline{display:flex;gap:10px;flex-wrap:wrap;align-items:flex-end}
label{display:grid;gap:4px;font-size:13px;color:var(--text-secondary)}
input,select,textarea{font:inherit;font-size:14px;color:var(--text-primary);background:var(--page);border:1px solid var(--axis);border-radius:8px;padding:7px 9px}
textarea{min-height:70px}
button,.button{font:inherit;font-size:14px;font-weight:600;border-radius:8px;padding:8px 14px;cursor:pointer;border:1px solid var(--axis);background:var(--surface-1);color:var(--text-primary);text-decoration:none;display:inline-block}
button.primary{background:var(--series-1);border-color:var(--series-1);color:#fff}
button.danger{background:var(--critical);border-color:var(--critical);color:#fff}
.actions{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-top:8px}
.flash{border-radius:12px;padding:12px 16px;font-size:14px;border:1px solid var(--good);background:var(--surface-1)}
.error{border-radius:8px;padding:10px 12px;font-size:14px;border:1px solid var(--critical);color:var(--text-primary);background:var(--surface-1)}
.pill{font-size:11px;font-weight:700;border:1px solid var(--axis);border-radius:6px;padding:1px 6px;margin-left:6px;color:var(--text-secondary)}
dl.kv{display:grid;grid-template-columns:max-content 1fr;gap:6px 16px;font-size:14px;margin:0}
dl.kv dt{color:var(--text-secondary)}
dl.kv dd{margin:0}
"""


def when(value) -> str:
    if value is None:
        return "–"
    if isinstance(value, datetime):
        return value.astimezone().strftime("%d-%m-%Y %H:%M")
    return escape(str(value))


def roas_text(value) -> str:
    return _ratio(value) if value is not None else "–"


def csrf_input(token: str) -> str:
    return f'<input type="hidden" name="csrf" value="{escape(token)}">'


def hidden(name: str, value) -> str:
    return f'<input type="hidden" name="{escape(name)}" value="{escape("" if value is None else str(value))}">'


def error_box(message: str | None) -> str:
    return f'<div class="error" role="alert">▲ {escape(message)}</div>' if message else ""


def flash(message: str | None) -> str:
    return f'<div class="flash" role="status">✓ {escape(message)}</div>' if message else ""


def layout(*, title: str, active: str, body: str, kill_switch: dict | None, generated_at: str) -> str:
    links = "".join(
        f'<a href="{href}"{" aria-current=page" if href == active else ""}>{escape(label)}</a>'
        for href, label in NAV
    )
    return (
        '<!DOCTYPE html><html lang="id"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{escape(title)} — Hermes</title><style>{_STYLE}{_UI_STYLE}</style></head>"
        '<body><div class="viz-root"><main>'
        f'<nav class="topbar"><span class="brand">Hermes</span>{links}</nav>'
        f"{kill_switch_banner(kill_switch)}{body}"
        f'<footer>UI lokal untuk staging · tidak mengubah Meta Ads · dibuat {escape(generated_at)}'
        "</footer></main></div></body></html>"
    )


def kill_switch_banner(state: dict | None) -> str:
    if state is None:
        return ""
    if state.get("engaged"):
        who = f" · oleh {escape(state['changed_by'])}" if state.get("changed_by") else ""
        return (
            '<div class="banner critical" role="alert"><b>▲ Kill switch AKTIF</b> — eksekusi perubahan '
            f'iklan diblokir. {escape(state.get("reason") or "")}{who} · <a href="/kill-switch">'
            'detail</a></div>'
        )
    return '<div class="banner ok">✓ Kill switch tidak aktif.</div>'


def tile(label: str, value: str, note: str = "") -> str:
    note_html = f'<div class="note">{escape(note)}</div>' if note else ""
    return (
        f'<div class="tile"><div class="label">{escape(label)}</div>'
        f'<div class="value">{escape(value)}</div>{note_html}</div>'
    )


def _pilot_card(block: dict) -> str:
    head = '<section class="card"><h2>Pilot</h2>'
    if not block["defined"]:
        message = block.get("message") or "Belum ada pilot."
        return (
            f'{head}<p class="sub">Belum ada pilot yang didefinisikan.</p>'
            f'<p class="muted">{escape(message)}</p>'
            '<p class="muted">Buat dengan <code>pilot init</code> (lihat docs/PILOT_RUNBOOK.md).</p></section>'
        )
    campaign = escape(block["meta_campaign_id"])
    if not block["started"]:
        return (
            f'{head}<p class="sub">Kampanye {campaign}</p>'
            f'<p>Pilot mulai {escape(str(block["start_date"]))}; status tersedia setelah hari pertama.</p></section>'
        )

    status = block["status"]
    total, thresholds = status["cumulative"], status["thresholds"]
    mode = "budget total" if total["budget_mode"] == "total" else "budget harian"
    tiles = "".join([
        tile("Spend kumulatif", _rp(total["spend"]),
              f"dari {_rp(total['budget_limit'])} · sisa {_rp(total['budget_remaining'])}"),
        tile("Pesanan pilot", str(total["orders"]), f"batal {total['cancelled_orders']}"),
        tile("Komisi", _rp(total["commission"]), f"tervalidasi {_rp(total['commission_validated'])}"),
        tile("ROAS", roas_text(total["roas"]),
              f"stop bila < {_ratio(thresholds['stop_roas'])} setelah spend ≥ "
              f"{_rp(thresholds['min_spend_before_stop'])} dan ≥ {thresholds['min_spend_days']} hari"),
        tile("Net", _rp(total["net_profit"]), f"tervalidasi {_rp(total['net_profit_validated'])}"),
    ])
    action = status["recommended_action"]
    kind, label = PILOT_ACTION_BADGE.get(action, ("warning", action))
    signals = "".join(f"<li>{escape(signal['message'])}</li>" for signal in status["stop_signals"])
    warnings = "".join(f"<li>{escape(warning)}</li>" for warning in status["warnings"])
    return (
        f'{head}<p class="sub">Hari {status["day"]}/{status["planned_days"]} · data s/d '
        f'{escape(str(status["as_of"]))} · kampanye {campaign} '
        f'({escape(status["campaign_status"] or "belum ada di staging")}) · {mode}</p>'
        f'<div class="tiles">{tiles}</div>'
        f'<p class="action"><span class="badge {kind}">{escape(label)}</span>'
        f'<span>{escape(ACTION_TEXT.get(action, action))}</span></p>'
        + (f'<ul class="plain">{signals}</ul>' if signals else "")
        + (f'<details><summary>Catatan ({len(status["warnings"])})</summary><ul class="plain">{warnings}</ul>'
           "</details>" if warnings else "")
        + "</section>"
    )


def request_action(item: dict) -> str:
    label = ACTION_LABEL.get(item["action"], item["action"])
    if item["action"] == "set_daily_budget" and item.get("new_budget") is not None:
        label += f" → {_rp(item['new_budget'])}"
    return escape(label)


def _approvals_card(approvals: dict) -> str:
    counts = (
        f'<div class="counts"><div><b>{approvals["pending"]}</b><span>menunggu persetujuan</span></div>'
        f'<div><b>{approvals["approved"]}</b><span>disetujui, belum dikerjakan</span></div>'
        f'<div><b>{approvals["overdue"]}</b><span>lewat tenggat</span></div></div>'
    )
    if approvals["open"]:
        rows = "".join(
            "<tr>"
            f'<td class="num"><a href="/approvals/{item["id"]}">#{item["id"]}</a></td>'
            f"<td>{request_action(item)}</td>"
            f'<td>{escape(item["meta_campaign_id"] or "–")}</td>'
            f'<td>{escape(STATUS_LABEL.get(item["status"], item["status"]))}</td>'
            f'<td>{escape((item["reason"] or "")[:120])}</td>'
            f'<td>{when(item["expires_at"])}{" ⚠ lewat tenggat" if item["overdue"] else ""}</td>'
            "</tr>"
            for item in approvals["open"]
        )
        table = (
            '<div class="scroll"><table><thead><tr><th class="num">ID</th><th>Aksi</th><th>Kampanye</th>'
            f"<th>Status</th><th>Alasan</th><th>Kedaluwarsa</th></tr></thead><tbody>{rows}</tbody></table></div>"
        )
    else:
        table = '<p class="ok">✓ Tidak ada permintaan terbuka.</p>'
    return (
        '<section class="card"><h2>Approval</h2>'
        '<p class="sub"><a href="/approvals">Buka halaman Approval</a> untuk menyetujui atau menolak.</p>'
        f"{counts}{table}</section>"
    )


def _alerts_card(alerts: list[dict], limit: int = 10) -> str:
    if alerts:
        items = "".join(
            f'<li><span class="badge {escape(alert["severity"])}">'
            f'{escape(_SEVERITY_LABEL[alert["severity"]])}</span><span>{escape(alert["message"])}</span></li>'
            for alert in alerts[:limit]
        )
        more = f'<p class="muted">+{len(alerts) - limit} alert lainnya.</p>' if len(alerts) > limit else ""
        body = f'<ul class="alerts">{items}</ul>{more}'
    else:
        body = '<p class="ok">✓ Tidak ada alert pada periode ini.</p>'
    return f'<section class="card"><h2>Alert</h2>{body}</section>'


def render_overview(data: dict, *, generated_at: str) -> str:
    kpis, period = data["kpis"], data["period"]
    freshness = escape(freshness_line(data["freshness"])).replace("\n", "<br>")
    tiles = "".join([
        tile("Komisi total", _rp(kpis["commission_total"]), f"{kpis['orders']} pesanan"),
        tile("Komisi iklan", _rp(kpis["commission_ads"]), "Sub ID iklan"),
        tile("Spend iklan", _rp(kpis["spend"])),
        tile("ROAS iklan", roas_text(kpis["roas_ads"])),
        tile("Net profit iklan", _rp(kpis["net_profit_ads"])),
        tile("Net bisnis", _rp(kpis["net_profit_business"]), "semua komisi − semua spend"),
    ])
    body = (
        f'<header><h1>Ringkasan</h1><p class="sub">{escape(str(period["start_date"]))} s/d '
        f'{escape(str(period["end_date"]))} (7 hari)</p><p class="sub">{freshness}</p></header>'
        f'<div class="tiles">{tiles}</div>'
        f'{_pilot_card(data["pilot"])}'
        f'<div class="grid2">{_approvals_card(data["approvals"])}{_alerts_card(data["alerts"])}</div>'
    )
    return layout(title="Ringkasan", active="/", body=body, kill_switch=data.get("kill_switch"),
                  generated_at=generated_at)


def render_message(title: str, message: str, *, generated_at: str) -> str:
    body = f'<section class="card"><h2>{escape(title)}</h2><p>{escape(message)}</p></section>'
    return layout(title=title, active="", body=body, kill_switch=None, generated_at=generated_at)
