"""Campaign effectiveness pages (read-only). Every value from data is escaped."""

from decimal import Decimal
from html import escape
from urllib.parse import urlencode

from src.affiliate_automation.pilot.text import _ratio
from src.affiliate_automation.reporting.html import _DECISION_LABEL, _SCRIPT, _line_chart
from src.affiliate_automation.reporting.monitoring import _rp
from src.affiliate_automation.ui.pages import (
    STATUS_LABEL,
    layout,
    request_action,
    roas_text,
    tile,
    when,
)

PERIOD_CHOICES = (7, 14, 30)
BAND_BADGE = {"below_stop": ("critical", "▲ di bawah stop"), "scale": ("good", "✓ capai scale")}
DETAIL_SERIES = (
    ("spend", "Spend", "var(--series-1)"),
    ("revenue", "Komisi kampanye", "var(--series-2)"),
)
SPEND_ONLY_SERIES = (("spend", "Spend", "var(--series-1)"),)


def _count(value) -> str:
    return f"{value or 0:,}".replace(",", ".")


def _percent(value) -> str:
    return f"{_ratio(value)}%" if value is not None else "–"


def _roas_cell(row: dict) -> str:
    text = escape(roas_text(row["roas"]))
    if row["roas_band"] in BAND_BADGE:
        kind, label = BAND_BADGE[row["roas_band"]]
        return f'{text} <span class="badge {kind}">{escape(label)}</span>'
    return text


def _decision(row: dict) -> str:
    recommendation = row.get("recommendation")
    if not recommendation:
        return "–"
    return escape(_DECISION_LABEL.get(recommendation["decision"], recommendation["decision"]))


def filter_query(filters: dict) -> str:
    """Query string that keeps the current period and attribution."""
    if filters.get("start") and filters.get("end"):
        params = {"start": filters["start"], "end": filters["end"]}
    else:
        params = {"days": filters["days"]}
    params["attribution"] = filters["attribution"]
    return urlencode(params)


def _filters_form(filters: dict, action: str) -> str:
    days = "".join(
        f'<option value="{value}"{" selected" if filters["days"] == value and not filters.get("start") else ""}>'
        f"{value} hari</option>"
        for value in PERIOD_CHOICES
    )
    modes = "".join(
        f'<option value="{value}"{" selected" if filters["attribution"] == value else ""}>{label}</option>'
        for value, label in (("sub_id", "Sub ID iklan (bawaan)"), ("product", "Semua komisi produk"))
    )
    return (
        f'<form class="inline" method="get" action="{escape(action)}">'
        f'<label>Periode<select name="days">{days}</select></label>'
        f'<label>Atau dari<input type="date" name="start" value="{escape(filters.get("start") or "")}"></label>'
        f'<label>sampai<input type="date" name="end" value="{escape(filters.get("end") or "")}"></label>'
        f'<label>Atribusi<select name="attribution">{modes}</select></label>'
        '<button type="submit">Terapkan</button></form>'
    )


def _thresholds(data: dict) -> str:
    rules = data["rules"]
    text = (f"Ambang: stop bila ROAS &lt; {_ratio(rules['stop_roas_below'])}, scale bila ≥ "
            f"{_ratio(rules['scale_roas_at_least'])} selama {rules['scale_consecutive_days']} hari "
            f"berturut-turut, minimal {rules['min_spend_days']} hari dan spend "
            f"{escape(_rp(rules['min_total_spend']))}.")
    if data.get("pilot_stop_roas") is not None:
        text += (f" Kampanye pilot memakai stop &lt; {_ratio(data['pilot_stop_roas'])}"
                 " (sisihkan margin untuk biaya, pajak dan retur).")
    return f'<p class="sub">{text} Rekomendasi bersifat saran.</p>'


def render_campaigns(data: dict, *, filters: dict, kill_switch: dict | None, generated_at: str) -> str:
    period, totals = data["period"], data["totals"]
    query = filter_query(filters)
    tiles = "".join([
        tile("Spend", _rp(totals["spend"]), f"{len(data['campaigns'])} kampanye"),
        tile("Komisi teratribusi", _rp(totals["revenue"]),
             f"{totals['attributable_campaigns']} kampanye dengan atribusi tunggal"),
        tile("Pesanan teratribusi", str(totals["orders"])),
    ])
    if data["campaigns"]:
        rows = []
        for row in data["campaigns"]:
            name = escape(row["campaign_name"] or row["meta_campaign_id"])
            pilot = '<span class="pill">PILOT</span>' if row["is_pilot"] else ""
            note = (f'<div class="muted">{escape(row["attribution_note"])}</div>'
                    if row["attribution_note"] else "")
            no_revenue = row["revenue"] is None
            rows.append(
                "<tr>"
                f'<td><a href="/campaigns/{escape(row["meta_campaign_id"])}?{escape(query)}">{name}</a>{pilot}'
                f'<div class="muted">{escape(row["meta_campaign_id"])}</div>{note}</td>'
                f'<td>{escape(row["status"] or "–")}</td>'
                f'<td class="num">{_rp(row["daily_budget"]) if row["daily_budget"] is not None else "–"}</td>'
                f'<td class="num">{_rp(row["spend"])}</td>'
                f'<td class="num">{row["spend_days"]}</td>'
                f'<td class="num">{_percent(row["ctr_percent"])}</td>'
                f'<td class="num">{_rp(row["cpc"]) if row["cpc"] is not None else "–"}</td>'
                f'<td class="num">{"–" if no_revenue else row["orders"]}</td>'
                f'<td class="num">{"–" if no_revenue else _rp(row["revenue"])}</td>'
                f'<td class="num">{_roas_cell(row)}</td>'
                f'<td class="num">{"–" if no_revenue else _rp(row["net_profit"])}</td>'
                f"<td>{_decision(row)}</td>"
                "</tr>"
            )
        table = (
            '<div class="scroll"><table><thead><tr><th>Kampanye</th><th>Status</th>'
            '<th class="num">Budget/hari</th><th class="num">Spend</th><th class="num">Hari</th>'
            '<th class="num">CTR</th><th class="num">CPC</th><th class="num">Pesanan</th>'
            '<th class="num">Komisi</th><th class="num">ROAS</th><th class="num">Net</th>'
            f'<th>Rekomendasi</th></tr></thead><tbody>{"".join(rows)}</tbody></table></div>'
        )
    else:
        table = ('<p class="muted">Belum ada kampanye aktif atau ber-spend pada periode ini. Data kampanye '
                 'diisi oleh <code>ingest_cli meta</code>.</p>')
    notes = "".join(f"<li>{escape(note)}</li>" for note in data["notes"] + data["warnings"])
    body = (
        f'<header><h1>Kampanye</h1><p class="sub">{escape(str(period["start_date"]))} s/d '
        f'{escape(str(period["end_date"]))} · atribusi {escape(data["attribution"]["mode"])}</p></header>'
        f'<section class="card">{_filters_form(filters, "/campaigns")}</section>'
        f'<div class="tiles">{tiles}</div>'
        f'<section class="card"><h2>Efektivitas per kampanye</h2>{_thresholds(data)}{table}'
        + (f'<details><summary>Catatan atribusi</summary><ul class="plain">{notes}</ul></details>'
           if notes else "")
        + "</section>"
    )
    return layout(title="Kampanye", active="/campaigns", body=body, kill_switch=kill_switch,
                  generated_at=generated_at)


def render_campaign_detail(data: dict, *, filters: dict, kill_switch: dict | None, generated_at: str) -> str:
    row, period = data["campaign"], data["period"]
    meta_id = escape(row["meta_campaign_id"])
    no_revenue = row["revenue"] is None
    product = escape(row["product_name"] or row["shop_product_id"] or "belum dipetakan")
    tiles = [
        tile("Spend", _rp(row["spend"]), f"{row['spend_days']} hari ber-spend"),
        tile("Rata-rata spend/hari", _rp(row["avg_daily_spend"]) if row["avg_daily_spend"] is not None else "–"),
        tile("Budget harian tercatat", _rp(row["daily_budget"]) if row["daily_budget"] is not None else "–"),
        tile("CTR", _percent(row["ctr_percent"]),
             f"{_count(row['clicks'])} klik dari {_count(row['impressions'])} tayangan"),
        tile("CPC", _rp(row["cpc"]) if row["cpc"] is not None else "–",
             f"impas {_rp(row['break_even_cpc'])}" if row["break_even_cpc"] is not None else ""),
        tile("CPM", _rp(row["cpm"]) if row["cpm"] is not None else "–"),
    ]
    if not no_revenue:
        tiles += [
            tile("Pesanan", str(row["orders"])),
            tile("Komisi", _rp(row["revenue"]), f"tervalidasi {_rp(row['revenue_validated'])}"),
            tile("ROAS", roas_text(row["roas"]),
                 f"stop bila < {_ratio(row['stop_roas'])}" if row["stop_roas"] is not None else ""),
            tile("Net profit", _rp(row["net_profit"])),
        ]
    recommendation = row.get("recommendation")
    if recommendation:
        reasons = "".join(f"<li>{escape(reason)}</li>" for reason in recommendation["reasons"])
        advice = (f'<p class="action"><b>Rekomendasi: {_decision(row)}</b></p>'
                  f'<ul class="plain">{reasons}</ul>')
    else:
        advice = f'<p class="muted">{escape(row["attribution_note"] or "Tidak ada rekomendasi.")}</p>'

    daily = row["daily"]
    series = SPEND_ONLY_SERIES if no_revenue else DETAIL_SERIES
    chart = _line_chart(daily, series) if daily else ""
    daily_rows = "".join(
        f'<tr><td>{escape(str(item["date"]))}</td><td class="num">{_rp(item["spend"])}</td>'
        f'<td class="num">{"–" if item["revenue"] is None else _rp(item["revenue"])}</td></tr>'
        for item in daily
    )
    budget_rows = "".join(
        f'<tr><td>{when(event.get("created_at"))}</td><td class="num">{_rp(Decimal(event["daily_budget"]))}</td>'
        f'<td class="num">{_rp(Decimal(event["previous"])) if event.get("previous") else "–"}</td>'
        f'<td>{escape(event["actor"])}</td></tr>'
        for event in data["budget_history"] if event.get("daily_budget")
    ) or '<tr><td colspan="4" class="muted">Belum ada pencatatan budget.</td></tr>'
    request_rows = "".join(
        f'<tr><td class="num"><a href="/approvals/{item["id"]}">#{item["id"]}</a></td>'
        f"<td>{request_action(item)}</td>"
        f'<td>{escape(STATUS_LABEL.get(item["status"], item["status"]))}</td>'
        f'<td>{escape(item["requested_by"] or "–")}</td><td>{when(item["created_at"])}</td></tr>'
        for item in data["requests"]
    ) or '<tr><td colspan="5" class="muted">Belum ada permintaan approval.</td></tr>'

    body = (
        f'<header><p class="sub"><a href="/campaigns?{escape(filter_query(filters))}">← Semua kampanye</a></p>'
        f'<h1>{escape(row["campaign_name"] or row["meta_campaign_id"])}'
        f'{"<span class=pill>PILOT</span>" if row["is_pilot"] else ""}</h1>'
        f'<p class="sub">ID {meta_id} · status {escape(row["status"] or "–")} · produk {product} · '
        f'{escape(str(period["start_date"]))} s/d {escape(str(period["end_date"]))} · atribusi '
        f'{escape(data["attribution"]["mode"])}</p></header>'
        f'<section class="card">{_filters_form(filters, "/campaigns/" + row["meta_campaign_id"])}</section>'
        f'<div class="tiles">{"".join(tiles)}</div>'
        f'<section class="card"><h2>Rekomendasi</h2>{advice}'
        '<div class="actions">'
        f'<a class="button" href="/approvals/new?campaign={meta_id}&amp;action=pause_campaign">Ajukan pause</a>'
        f'<a class="button" href="/approvals/new?campaign={meta_id}&amp;action=set_daily_budget">'
        "Ajukan ubah budget</a>"
        f'<a class="button" href="/budget?campaign={meta_id}">Catat budget dari Ads Manager</a>'
        "</div></section>"
        f'<section class="card"><h2>Spend dan komisi harian</h2>'
        f'<p class="sub">{"Komisi tidak bisa diatribusikan ke kampanye ini; hanya spend." if no_revenue else "Komisi produk yang dipromosikan kampanye ini saja."}</p>'
        f'{chart}<details><summary>Tabel harian</summary><div class="scroll"><table><thead><tr><th>Tanggal</th>'
        f'<th class="num">Spend</th><th class="num">Komisi</th></tr></thead><tbody>{daily_rows}</tbody></table>'
        "</div></details></section>"
        '<div class="grid2">'
        '<section class="card"><h2>Riwayat budget tercatat</h2><div class="scroll"><table><thead><tr>'
        '<th>Waktu</th><th class="num">Budget</th><th class="num">Sebelumnya</th><th>Oleh</th></tr></thead>'
        f"<tbody>{budget_rows}</tbody></table></div></section>"
        '<section class="card"><h2>Riwayat approval</h2><div class="scroll"><table><thead><tr>'
        '<th class="num">ID</th><th>Aksi</th><th>Status</th><th>Diajukan</th><th>Waktu</th></tr></thead>'
        f"<tbody>{request_rows}</tbody></table></div></section></div>"
        f"<script>{_SCRIPT}</script>"
    )
    return layout(title=row["campaign_name"] or row["meta_campaign_id"], active="/campaigns", body=body,
                  kill_switch=kill_switch, generated_at=generated_at)
