"""Approval, budget and kill switch pages. Every value from data is escaped.

Every state-changing form posts with a CSRF token. Approvals and budgets go
through a preview (rolled back) and an explicit confirmation (committed).
"""

from html import escape
from urllib.parse import urlencode

from src.affiliate_automation.reporting.monitoring import _rp
from src.affiliate_automation.services.ads_control.engine import ALL_STATUSES, OPEN_STATUSES
from src.affiliate_automation.services.ads_control.policy import SET_DAILY_BUDGET, SUPPORTED_ACTIONS
from src.affiliate_automation.ui.pages import (
    ACTION_LABEL,
    STATUS_LABEL,
    csrf_input,
    error_box,
    flash,
    hidden,
    layout,
    request_action,
    tile,
    when,
)

DECISION_LABEL = {"approve": "Setujui", "reject": "Tolak", "cancel": "Batalkan"}
DONE_MESSAGE = {
    "proposed": "Permintaan diajukan. Menunggu persetujuan.",
    "approve": "Permintaan disetujui. Kerjakan perubahannya di Ads Manager.",
    "reject": "Permintaan ditolak.",
    "cancel": "Permintaan dibatalkan.",
    "budget": "Budget harian dicatat.",
    "kill": "Kill switch diaktifkan.",
}
EVENT_LABEL = {
    "proposed": "Diajukan", "approved": "Disetujui", "rejected": "Ditolak", "cancelled": "Dibatalkan",
    "expired": "Kedaluwarsa", "execution_blocked": "Eksekusi diblokir", "executed": "Dieksekusi",
}
APPROVED_NOTE = ("Hermes tidak mengubah iklan. Lakukan perubahan ini sendiri di Ads Manager; bila budget "
                 "berubah, catat budget barunya di halaman Budget.")


def _money_or_dash(value) -> str:
    return _rp(value) if value is not None else "–"


def _status(value: str) -> str:
    return escape(STATUS_LABEL.get(value, value))


def _actor_input(actor: str | None) -> str:
    return (f'<label>Nama kamu (tercatat di audit)<input name="actor" required maxlength="100" '
            f'value="{escape(actor or "")}" autocomplete="name"></label>')


# -- approvals list ------------------------------------------------------------------


def render_approvals(data: dict, *, status: str | None, kill_switch: dict | None, generated_at: str) -> str:
    filters = ['<a href="/approvals"' + (' aria-current=page' if status is None else "") + ">Semua</a>"]
    filters += [
        f'<a href="/approvals?{urlencode({"status": value})}"'
        + (" aria-current=page" if status == value else "") + f">{_status(value)}</a>"
        for value in ALL_STATUSES
    ]
    if data["requests"]:
        rows = "".join(
            "<tr>"
            f'<td class="num"><a href="/approvals/{item["id"]}">#{item["id"]}</a></td>'
            f"<td>{request_action(item)}</td>"
            f'<td><a href="/campaigns/{escape(item["meta_campaign_id"] or "")}">'
            f'{escape(item["meta_campaign_id"] or "–")}</a></td>'
            f'<td>{_status(item["status"])}{" ⚠ lewat tenggat" if item["overdue"] else ""}</td>'
            f'<td>{escape((item["reason"] or "")[:120])}</td>'
            f'<td>{escape(item["requested_by"] or "–")}</td>'
            f'<td>{when(item["created_at"])}</td><td>{when(item["expires_at"])}</td>'
            "</tr>"
            for item in data["requests"]
        )
        table = (
            '<div class="scroll"><table><thead><tr><th class="num">ID</th><th>Aksi</th><th>Kampanye</th>'
            "<th>Status</th><th>Alasan</th><th>Diajukan oleh</th><th>Dibuat</th><th>Kedaluwarsa</th></tr></thead>"
            f"<tbody>{rows}</tbody></table></div>"
        )
    else:
        table = '<p class="muted">Tidak ada permintaan untuk filter ini.</p>'
    body = (
        '<header><h1>Approval</h1><p class="sub">Setiap perubahan iklan wajib disetujui manusia. Hermes hanya '
        "mencatat; perubahan dikerjakan di Ads Manager.</p></header>"
        '<div class="actions"><a class="button" href="/approvals/new">+ Ajukan perubahan</a></div>'
        f'<section class="card"><nav class="topbar">{"".join(filters)}</nav>{table}</section>'
    )
    return layout(title="Approval", active="/approvals", body=body, kill_switch=kill_switch,
                  generated_at=generated_at)


# -- approval detail and decisions ------------------------------------------------------


def _request_facts(item: dict) -> str:
    budget = ""
    if item["action"] == SET_DAILY_BUDGET:
        budget = (f"<dt>Budget</dt><dd>{_money_or_dash(item['old_budget'])} → "
                  f"{_money_or_dash(item['new_budget'])}</dd>")
    campaign = escape(item["meta_campaign_id"] or "–")
    if item.get("campaign_name"):
        campaign += f" · {escape(item['campaign_name'])}"
    return (
        '<dl class="kv">'
        f"<dt>Aksi</dt><dd>{escape(ACTION_LABEL.get(item['action'], item['action']))}</dd>"
        f'<dt>Kampanye</dt><dd><a href="/campaigns/{escape(item["meta_campaign_id"] or "")}">{campaign}</a></dd>'
        f"{budget}"
        f"<dt>Status</dt><dd>{_status(item['status'])}{' ⚠ lewat tenggat' if item.get('overdue') else ''}</dd>"
        f"<dt>Alasan</dt><dd>{escape(item['reason'] or '')}</dd>"
        f"<dt>Diajukan oleh</dt><dd>{escape(item['requested_by'] or '–')} · {when(item['created_at'])}</dd>"
        f"<dt>Disetujui oleh</dt><dd>{escape(item['approved_by'] or '–')}"
        f"{' · ' + when(item['approved_at']) if item['approved_at'] else ''}</dd>"
        f"<dt>Kedaluwarsa</dt><dd>{when(item['expires_at'])}</dd>"
        "</dl>"
    )


def _decision_form(item: dict, *, csrf: str, actor: str | None, error: str | None) -> str:
    if item["status"] not in OPEN_STATUSES:
        return f'{error_box(error)}<p class="muted">Permintaan ini sudah ditutup; tidak ada tindakan lagi.</p>'
    buttons = []
    if item["status"] == "pending":
        buttons.append('<button class="primary" name="decision" value="approve">Pratinjau setujui</button>')
    buttons.append('<button name="decision" value="reject">Pratinjau tolak</button>')
    buttons.append('<button name="decision" value="cancel">Pratinjau batalkan</button>')
    note = APPROVED_NOTE if item["status"] == "approved" else (
        "Pilih tindakan. Kamu akan melihat pratinjau dulu; belum ada yang tersimpan sebelum dikonfirmasi.")
    return (
        f'<p class="sub">{escape(note)}</p>{error_box(error)}'
        f'<form class="stack" method="post" action="/approvals/{item["id"]}/decide">'
        f'{csrf_input(csrf)}{hidden("step", "preview")}{_actor_input(actor)}'
        '<label>Catatan (opsional)<textarea name="note" maxlength="2000"></textarea></label>'
        f'<div class="actions">{"".join(buttons)}</div></form>'
    )


def render_approval(data: dict, *, csrf: str, actor: str | None, done: str | None, error: str | None,
                    kill_switch: dict | None, generated_at: str) -> str:
    item = data["request"]
    events = "".join(
        f"<tr><td>{when(event['created_at'])}</td>"
        f"<td>{escape(EVENT_LABEL.get(event['event'], event['event']))}</td>"
        f"<td>{escape(event['actor'])}</td>"
        f"<td>{escape(str((event.get('details') or {}).get('note') or ''))}</td></tr>"
        for event in data["events"]
    ) or '<tr><td colspan="4" class="muted">Belum ada catatan audit.</td></tr>'
    body = (
        f'<header><p class="sub"><a href="/approvals">← Semua approval</a></p>'
        f'<h1>Permintaan #{item["id"]}</h1></header>'
        f"{flash(DONE_MESSAGE.get(done))}"
        f'<div class="grid2"><section class="card"><h2>Detail</h2>{_request_facts(item)}</section>'
        f'<section class="card"><h2>Tindakan</h2>{_decision_form(item, csrf=csrf, actor=actor, error=error)}'
        "</section></div>"
        '<section class="card"><h2>Jejak audit</h2><div class="scroll"><table><thead><tr><th>Waktu</th>'
        f"<th>Kejadian</th><th>Oleh</th><th>Catatan</th></tr></thead><tbody>{events}</tbody></table></div></section>"
    )
    return layout(title=f"Permintaan #{item['id']}", active="/approvals", body=body, kill_switch=kill_switch,
                  generated_at=generated_at)


def render_decision_preview(data: dict, result: dict, *, decision: str, actor: str, note: str | None,
                            csrf: str, kill_switch: dict | None, generated_at: str) -> str:
    item = data["request"]
    label = DECISION_LABEL[decision]
    if result["status"] == "expired":
        outcome = ("Permintaan ini sudah lewat tenggat. Konfirmasi akan menandainya <b>kedaluwarsa</b>, "
                   "bukan " + escape(label.lower()) + ".")
    else:
        outcome = f"Status akan berubah menjadi <b>{_status(result['status'])}</b>."
    extra = f'<p class="sub">{escape(APPROVED_NOTE)}</p>' if result["status"] == "approved" else ""
    body = (
        f'<header><h1>Pratinjau: {escape(label)} permintaan #{item["id"]}</h1>'
        '<p class="sub">Belum ada yang tersimpan.</p></header>'
        f'<section class="card">{_request_facts(item)}<p>{outcome}</p>'
        f"<p>Oleh <b>{escape(actor)}</b>{' · catatan: ' + escape(note) if note else ''}</p>{extra}"
        f'<form method="post" action="/approvals/{item["id"]}/decide">{csrf_input(csrf)}'
        f'{hidden("step", "confirm")}{hidden("decision", decision)}{hidden("actor", actor)}{hidden("note", note)}'
        f'<div class="actions"><button class="primary">Konfirmasi {escape(label.lower())}</button>'
        f'<a class="button" href="/approvals/{item["id"]}">Batal</a></div></form></section>'
    )
    return layout(title="Pratinjau", active="/approvals", body=body, kill_switch=kill_switch,
                  generated_at=generated_at)


# -- propose -------------------------------------------------------------------------------


def _campaign_options(choices: list[dict], selected: str | None) -> str:
    options = ['<option value="">— pilih kampanye —</option>']
    for item in choices:
        budget = f" · {_rp(item['daily_budget'])}/hari" if item["daily_budget"] is not None else ""
        options.append(
            f'<option value="{escape(item["meta_campaign_id"])}"'
            f'{" selected" if item["meta_campaign_id"] == selected else ""}>'
            f'{escape(item["campaign_name"] or item["meta_campaign_id"])} ({escape(item["meta_campaign_id"])}, '
            f'{escape(item["status"] or "–")}){escape(budget)}</option>'
        )
    return "".join(options)


def render_propose_form(choices: list[dict], values: dict, *, csrf: str, error: str | None,
                        kill_switch: dict | None, generated_at: str) -> str:
    actions = "".join(
        f'<option value="{value}"{" selected" if values.get("action") == value else ""}>'
        f"{escape(ACTION_LABEL[value])}</option>"
        for value in SUPPORTED_ACTIONS
    )
    body = (
        '<header><p class="sub"><a href="/approvals">← Semua approval</a></p><h1>Ajukan perubahan</h1>'
        '<p class="sub">Permintaan berlaku sampai tenggat (bawaan 24 jam) dan wajib disetujui manusia.</p></header>'
        f'<section class="card">{error_box(error)}'
        f'<form class="stack" method="post" action="/approvals/new">{csrf_input(csrf)}{hidden("step", "preview")}'
        f'<label>Aksi<select name="action" required>{actions}</select></label>'
        f'<label>Kampanye<select name="campaign_id" required>{_campaign_options(choices, values.get("campaign_id"))}'
        "</select></label>"
        '<label>Budget harian baru (Rp, hanya untuk ubah budget)<input name="new_budget" inputmode="numeric" '
        f'value="{escape(values.get("new_budget") or "")}" placeholder="mis. 50000"></label>'
        '<label>Alasan (min. 10 karakter)<textarea name="reason" required maxlength="2000">'
        f'{escape(values.get("reason") or "")}</textarea></label>'
        f'{_actor_input(values.get("actor"))}'
        '<div class="actions"><button class="primary">Pratinjau</button></div></form></section>'
    )
    return layout(title="Ajukan perubahan", active="/approvals", body=body, kill_switch=kill_switch,
                  generated_at=generated_at)


def render_propose_preview(result: dict, values: dict, *, csrf: str, kill_switch: dict | None,
                           generated_at: str) -> str:
    fields = "".join(hidden(name, values.get(name)) for name in ("action", "campaign_id", "new_budget", "reason", "actor"))
    body = (
        '<header><h1>Pratinjau permintaan</h1><p class="sub">Belum ada yang tersimpan. Kebijakan budget sudah '
        "diperiksa.</p></header>"
        f'<section class="card">{_request_facts(result)}'
        f'<form method="post" action="/approvals/new">{csrf_input(csrf)}{hidden("step", "confirm")}{fields}'
        '<div class="actions"><button class="primary">Konfirmasi ajukan</button>'
        f'<a class="button" href="/approvals/new?{escape(urlencode({"campaign": values.get("campaign_id") or "", "action": values.get("action") or ""}))}">Ubah</a>'
        "</div></form></section>"
    )
    return layout(title="Pratinjau", active="/approvals", body=body, kill_switch=kill_switch,
                  generated_at=generated_at)


# -- budget ----------------------------------------------------------------------------------


def render_budget(data: dict, policy, choices: list[dict], values: dict, *, csrf: str, error: str | None,
                  done: str | None, kill_switch: dict | None, generated_at: str) -> str:
    over = data["active_total"] > policy.max_account_daily_budget
    tiles = "".join([
        tile("Budget aktif akun", _rp(data["active_total"]),
             f"batas akun {_rp(policy.max_account_daily_budget)}/hari" + (" — MELEBIHI" if over else "")),
        tile("Maks per kampanye", _rp(policy.max_campaign_daily_budget), "per hari"),
        tile("Minimum", _rp(policy.min_daily_budget), "per hari"),
        tile("Kenaikan maks", f"{policy.max_budget_increase_pct}%", "per permintaan"),
        tile("Tenggat approval", f"{int(policy.approval_ttl.total_seconds() // 3600)} jam"),
    ])
    rows = "".join(
        "<tr>"
        f'<td><a href="/campaigns/{escape(item["meta_campaign_id"])}">'
        f'{escape(item["campaign_name"] or item["meta_campaign_id"])}</a>'
        f'<div class="muted">{escape(item["meta_campaign_id"])}</div></td>'
        f'<td>{escape(item["status"] or "–")}</td>'
        f'<td class="num">{_money_or_dash(item["daily_budget"])}</td>'
        "<td>" + (f'{escape(item["last_recorded"]["actor"])} · {when(item["last_recorded"]["created_at"])}'
                  if item["last_recorded"] else '<span class="muted">belum pernah</span>')
        + ('<div><span class="badge warning">● Belum dicatat</span> approval perubahan budget akan ditolak '
           "sampai budget kampanye aktif ini dicatat.</div>" if item["active"] and item["daily_budget"] is None
           else "") + "</td>"
        f'<td class="num">{item["open_requests"]}</td>'
        "</tr>"
        for item in data["campaigns"]
    ) or '<tr><td colspan="5" class="muted">Belum ada kampanye di staging; jalankan ingest_cli meta.</td></tr>'
    body = (
        '<header><h1>Budget</h1><p class="sub">Meta belum mengirim budget kampanye ke Hermes. Catat budget '
        "harian yang terlihat di Ads Manager agar batas kebijakan bisa diperiksa.</p></header>"
        f"{flash(DONE_MESSAGE.get(done))}"
        f'<div class="tiles">{tiles}</div>'
        '<section class="card"><h2>Kampanye</h2><div class="scroll"><table><thead><tr><th>Kampanye</th>'
        '<th>Status</th><th class="num">Budget/hari tercatat</th><th>Terakhir dicatat</th>'
        f'<th class="num">Approval terbuka</th></tr></thead><tbody>{rows}</tbody></table></div></section>'
        f'<section class="card"><h2>Catat budget dari Ads Manager</h2>{error_box(error)}'
        f'<form class="stack" method="post" action="/budget/record">{csrf_input(csrf)}{hidden("step", "preview")}'
        f'<label>Kampanye<select name="campaign_id" required>{_campaign_options(choices, values.get("campaign_id"))}'
        "</select></label>"
        '<label>Budget harian di Ads Manager (Rp)<input name="daily_budget" required inputmode="numeric" '
        f'value="{escape(values.get("daily_budget") or "")}" placeholder="mis. 50000"></label>'
        f'{_actor_input(values.get("actor"))}'
        '<div class="actions"><button class="primary">Pratinjau</button></div></form></section>'
    )
    return layout(title="Budget", active="/budget", body=body, kill_switch=kill_switch, generated_at=generated_at)


def render_budget_preview(result: dict, values: dict, *, csrf: str, kill_switch: dict | None,
                          generated_at: str) -> str:
    fields = "".join(hidden(name, values.get(name)) for name in ("campaign_id", "daily_budget", "actor"))
    body = (
        '<header><h1>Pratinjau pencatatan budget</h1><p class="sub">Belum ada yang tersimpan.</p></header>'
        '<section class="card"><dl class="kv">'
        f"<dt>Kampanye</dt><dd>{escape(result['meta_campaign_id'])}</dd>"
        f"<dt>Sebelumnya</dt><dd>{_money_or_dash(result['previous'])}</dd>"
        f"<dt>Budget baru</dt><dd>{_money_or_dash(result['daily_budget'])}</dd>"
        f"<dt>Oleh</dt><dd>{escape(values.get('actor') or '')}</dd></dl>"
        f'<form method="post" action="/budget/record">{csrf_input(csrf)}{hidden("step", "confirm")}{fields}'
        '<div class="actions"><button class="primary">Konfirmasi catat</button>'
        f'<a class="button" href="/budget?{escape(urlencode({"campaign": values.get("campaign_id") or ""}))}">Ubah</a>'
        "</div></form></section>"
    )
    return layout(title="Pratinjau", active="/budget", body=body, kill_switch=kill_switch, generated_at=generated_at)


# -- kill switch -------------------------------------------------------------------------------


def render_kill_switch(state: dict, *, csrf: str, actor: str | None, error: str | None, done: str | None,
                       audit: str | None, generated_at: str) -> str:
    facts = (
        '<dl class="kv">'
        f"<dt>Status</dt><dd>{'<b>AKTIF</b> — eksekusi diblokir' if state['engaged'] else 'Tidak aktif'}</dd>"
        f"<dt>Alasan</dt><dd>{escape(state.get('reason') or '–')}</dd>"
        f"<dt>Diubah oleh</dt><dd>{escape(state.get('changed_by') or '–')}</dd>"
        f"<dt>Waktu</dt><dd>{escape(state.get('changed_at') or '–')}</dd></dl>"
    )
    audit_note = ('<p class="error">Kill switch aktif, tetapi catatan audit gagal disimpan ke database.</p>'
                  if audit == "not-recorded" else "")
    if state["engaged"]:
        form = '<p class="muted">Kill switch sudah aktif.</p>'
    else:
        form = (
            f"{error_box(error)}"
            f'<form class="stack" method="post" action="/kill-switch/engage">{csrf_input(csrf)}'
            '<label>Alasan<textarea name="reason" required maxlength="500"></textarea></label>'
            f"{_actor_input(actor)}"
            '<div class="actions"><button class="danger">Aktifkan kill switch sekarang</button></div></form>'
        )
    body = (
        '<header><h1>Kill switch</h1><p class="sub">Rem darurat Hermes: selama aktif, tidak ada perubahan '
        "iklan yang boleh dieksekusi. Mengaktifkan berlaku langsung.</p></header>"
        f"{flash(DONE_MESSAGE.get(done))}{audit_note}"
        f'<div class="grid2"><section class="card"><h2>Status</h2>{facts}</section>'
        f'<section class="card"><h2>Aktifkan</h2>{form}</section></div>'
        '<section class="card"><h2>Melepas kill switch</h2><p>Sengaja hanya lewat CLI, supaya melepas rem lebih '
        "sulit daripada menginjaknya:</p>"
        "<pre>.venv\\Scripts\\python.exe -m src.affiliate_automation.services.ads_control.cli kill-switch release "
        '--actor &lt;nama&gt; --reason "&lt;alasan&gt;" --commit</pre></section>'
    )
    return layout(title="Kill switch", active="/kill-switch", body=body, kill_switch=state,
                  generated_at=generated_at)
