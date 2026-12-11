"""Render monitoring data as one self-contained HTML dashboard.

No external assets or scripts: inline CSS, inline SVG charts and a small inline
script for tooltips. Every value taken from data is HTML-escaped; the chart
data embedded for the script is JSON with ``<`` escaped.
"""

import json
from datetime import date
from decimal import Decimal
from html import escape

from src.affiliate_automation.reporting.monitoring import freshness_line

# Reference palette (dataviz skill): categorical slots 1–3, validated adjacent
# in both modes; status colours are reserved and always paired with a label.
_STYLE = """
.viz-root{color-scheme:light;--page:#f9f9f9;--surface-1:#ffffff;--text-primary:#191919;
--text-secondary:#666666;--grid:#e7e7e7;--axis:#c2c2c2;--border:rgba(11,11,11,.10);
--series-1:#257de0;--series-2:#f47230;--series-3:#00b894;
--critical:#dc3c3d;--serious:#f18a59;--warning:#fbb315;--good:#0aac23;--good-text:#006c10}
@media (prefers-color-scheme:dark){:root:where(:not([data-theme="light"])) .viz-root{color-scheme:dark;
--page:#0b0b0b;--surface-1:#191919;--text-primary:#efefef;--text-secondary:#9c9c9c;--grid:#303030;
--axis:#474747;--border:rgba(255,255,255,.10);--series-1:#338ced;--series-2:#e76624;--series-3:#00a888;
--good-text:#53c556}}
:root[data-theme="dark"] .viz-root{color-scheme:dark;--page:#0b0b0b;--surface-1:#191919;
--text-primary:#efefef;--text-secondary:#9c9c9c;--grid:#303030;--axis:#474747;
--border:rgba(255,255,255,.10);--series-1:#338ced;--series-2:#e76624;--series-3:#00a888;--good-text:#53c556}
*{box-sizing:border-box}
body{margin:0}
.viz-root{font-family:system-ui,-apple-system,"Segoe UI",sans-serif;background:var(--page);
color:var(--text-primary);padding:24px;min-height:100vh}
main{max-width:1120px;margin:0 auto;display:grid;gap:16px}
header h1{font-size:22px;margin:0 0 4px}
.sub{color:var(--text-secondary);font-size:13px;margin:0}
.card{background:var(--surface-1);border:1px solid var(--border);border-radius:12px;padding:16px 18px}
.card h2{font-size:15px;margin:0 0 4px}
.card .sub{margin-bottom:12px}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:12px}
.tile{background:var(--surface-1);border:1px solid var(--border);border-radius:12px;padding:14px 16px}
.tile .label{font-size:12px;color:var(--text-secondary)}
.tile .value{font-size:22px;font-weight:600;margin-top:6px}
.tile .note{font-size:12px;color:var(--text-secondary);margin-top:4px}
.alerts{list-style:none;margin:0;padding:0;display:grid;gap:8px}
.alerts li{display:flex;gap:10px;align-items:flex-start;font-size:14px}
.badge{display:inline-flex;align-items:center;gap:4px;font-size:11px;font-weight:700;border-radius:6px;
padding:2px 7px;white-space:nowrap;color:#fff}
.badge.critical{background:var(--critical)}
.badge.serious{background:var(--serious)}
.badge.warning{background:var(--warning);color:#0b0b0b}
.ok{color:var(--good-text);font-size:14px}
.legend{display:flex;gap:16px;flex-wrap:wrap;font-size:12px;color:var(--text-secondary);margin-bottom:8px}
.legend span{display:inline-flex;align-items:center;gap:6px}
.swatch{width:12px;height:3px;border-radius:2px;display:inline-block}
.chart{position:relative}
svg{display:block;width:100%;height:auto;overflow:visible}
svg text{font-family:inherit;font-variant-numeric:tabular-nums}
.tick{fill:var(--text-secondary);font-size:11px}
.end-label{font-size:11px;fill:var(--text-primary)}
.tooltip{position:absolute;pointer-events:none;background:var(--surface-1);color:var(--text-primary);
border:1px solid var(--border);border-radius:8px;padding:8px 10px;font-size:12px;
box-shadow:0 4px 16px rgba(0,0,0,.12);display:none;min-width:150px;z-index:2}
.tooltip b{display:block;margin-bottom:4px}
.tooltip div{display:flex;justify-content:space-between;gap:12px;font-variant-numeric:tabular-nums}
table{width:100%;border-collapse:collapse;font-size:13px}
th,td{padding:7px 8px;border-bottom:1px solid var(--grid);text-align:left;vertical-align:top}
th{color:var(--text-secondary);font-weight:600;font-size:12px}
td.num,th.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.scroll{overflow-x:auto}
details summary{cursor:pointer;color:var(--text-secondary);font-size:12px;margin-top:10px}
.muted{color:var(--text-secondary)}
footer{color:var(--text-secondary);font-size:12px}
@media (forced-colors:active){.swatch,.badge{forced-color-adjust:none}}
"""

_SCRIPT = """
(function(){
  function fmt(v){return 'Rp ' + Math.round(v).toLocaleString('id-ID');}
  document.querySelectorAll('[data-line-chart]').forEach(function(box){
    var data = JSON.parse(box.querySelector('script[type="application/json"]').textContent);
    var svg = box.querySelector('svg'), tip = box.querySelector('.tooltip');
    var cross = svg.querySelector('.crosshair'), overlay = svg.querySelector('.overlay');
    function show(evt){
      var pt = svg.createSVGPoint(); pt.x = evt.clientX; pt.y = evt.clientY;
      var p = pt.matrixTransform(svg.getScreenCTM().inverse());
      var i = Math.round((p.x - data.x0) / data.step);
      i = Math.max(0, Math.min(data.rows.length - 1, i));
      var x = data.x0 + i * data.step, row = data.rows[i];
      cross.setAttribute('x1', x); cross.setAttribute('x2', x); cross.style.display = '';
      var html = '<b>' + row.date + '</b>';
      data.series.forEach(function(s){
        html += '<div><span>' + s.label + '</span><span>' + fmt(row[s.key]) + '</span></div>';
      });
      tip.innerHTML = html; tip.style.display = 'block';
      var box2 = box.getBoundingClientRect(), left = evt.clientX - box2.left + 14;
      if (left + tip.offsetWidth > box2.width) left = evt.clientX - box2.left - tip.offsetWidth - 14;
      tip.style.left = left + 'px'; tip.style.top = (evt.clientY - box2.top + 10) + 'px';
    }
    overlay.addEventListener('mousemove', show);
    overlay.addEventListener('mouseleave', function(){tip.style.display='none'; cross.style.display='none';});
  });
  document.querySelectorAll('[data-bar-chart]').forEach(function(box){
    var tip = box.querySelector('.tooltip');
    box.querySelectorAll('[data-tip]').forEach(function(el){
      el.addEventListener('mousemove', function(evt){
        tip.innerHTML = el.getAttribute('data-tip'); tip.style.display = 'block';
        var b = box.getBoundingClientRect();
        tip.style.left = Math.min(evt.clientX - b.left + 14, b.width - tip.offsetWidth) + 'px';
        tip.style.top = (evt.clientY - b.top + 10) + 'px';
      });
      el.addEventListener('mouseleave', function(){tip.style.display='none';});
    });
  });
})();
"""

_SEVERITY_LABEL = {"critical": "▲ Kritis", "serious": "◆ Serius", "warning": "● Perhatian"}
_DECISION_LABEL = {
    "scale": "Scale", "maintain": "Maintain", "stop": "Stop", "insufficient_data": "Data kurang",
}


def _num(value) -> Decimal:
    return Decimal(str(value)) if value is not None else Decimal("0")


def money(value, currency: str = "IDR") -> str:
    if value is None:
        return "–"
    amount = _num(value).quantize(Decimal("1"))
    prefix = "Rp" if currency == "IDR" else currency
    return f"{prefix} {amount:,}".replace(",", ".")


def _compact(value: Decimal) -> str:
    value = abs(value)
    if value >= 1_000_000:
        return f"{(value / 1_000_000).quantize(Decimal('0.1'))}jt".replace(".", ",")
    if value >= 1_000:
        return f"{(value / 1_000).quantize(Decimal('1'))}rb"
    return f"{value.quantize(Decimal('1'))}"


def _nice_max(value: Decimal) -> Decimal:
    if value <= 0:
        return Decimal("1000")
    magnitude = Decimal(10) ** (len(str(int(value))) - 1)
    for step in (1, 2, 2.5, 5, 10):
        candidate = magnitude * Decimal(str(step))
        if candidate >= value:
            return candidate
    return magnitude * 10


DASHBOARD_SERIES = (
    ("spend", "Spend iklan", "var(--series-1)"),
    ("commission_ads", "Komisi iklan", "var(--series-2)"),
    ("commission_non_ads", "Komisi non-iklan", "var(--series-3)"),
)


def _line_chart(daily: list[dict], series=DASHBOARD_SERIES) -> str:
    """Daily Rupiah lines on one axis; ``series`` is (key, label, colour) tuples."""
    width, height = 1040, 300
    left, right, top, bottom = 56, 130, 12, 28
    plot_w, plot_h = width - left - right, height - top - bottom
    count = len(daily)
    step = plot_w / (count - 1) if count > 1 else 0
    top_value = _nice_max(max((_num(row[key]) for row in daily for key, *_ in series), default=Decimal("0")))

    def x(index: int) -> float:
        return left + (index * step if count > 1 else plot_w / 2)

    def y(value) -> float:
        return top + plot_h - float(_num(value) / top_value) * plot_h

    parts = [f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="Spend dan komisi harian">']
    for tick in range(5):
        value = top_value * tick / 4
        ty = y(value)
        parts.append(
            f'<line x1="{left}" x2="{left + plot_w}" y1="{ty:.1f}" y2="{ty:.1f}" '
            f'stroke="var({"--axis" if tick == 0 else "--grid"})" stroke-width="1"/>'
            f'<text class="tick" x="{left - 8}" y="{ty + 4:.1f}" text-anchor="end">{_compact(value)}</text>'
        )
    label_every = max(1, round(count / 7))
    ticks = set(range(0, count, label_every))
    # Label the last day too, unless a regular tick sits right before it.
    if count and (count - 1) - max(ticks) >= label_every / 2:
        ticks.add(count - 1)
    for index, row in enumerate(daily):
        if index in ticks:
            day = row["date"]
            text = day.strftime("%d/%m") if isinstance(day, date) else escape(str(day))
            parts.append(f'<text class="tick" x="{x(index):.1f}" y="{height - 8}" text-anchor="middle">{text}</text>')

    ends = []
    for key, label, colour in series:
        points = " ".join(f"{x(i):.1f},{y(row[key]):.1f}" for i, row in enumerate(daily))
        parts.append(
            f'<polyline points="{points}" fill="none" stroke="{colour}" stroke-width="2" '
            'stroke-linejoin="round" stroke-linecap="round"/>'
        )
        if daily:
            ends.append([y(daily[-1][key]), label, colour, x(count - 1)])
    # Direct labels at line ends, pushed apart so they never overlap.
    # Direct labels at line ends: pushed apart so they never overlap, and kept
    # inside the plot so they never collide with the date axis.
    for item in ends:
        item.append(item[0])  # the end point itself stays on the line
    ends.sort(key=lambda item: item[0])
    for index in range(1, len(ends)):
        ends[index][0] = max(ends[index][0], ends[index - 1][0] + 15)
    overflow = ends[-1][0] - (top + plot_h - 4) if ends else 0
    if overflow > 0:
        for item in ends:
            item[0] -= overflow
    for label_y, label, colour, end_x, point_y in ends:
        parts.append(
            f'<circle cx="{end_x:.1f}" cy="{point_y:.1f}" r="3" fill="{colour}"/>'
            f'<text class="end-label" x="{end_x + 8:.1f}" y="{label_y + 4:.1f}">{escape(label)}</text>'
        )
    parts.append(
        f'<line class="crosshair" x1="0" x2="0" y1="{top}" y2="{top + plot_h}" '
        'stroke="var(--axis)" stroke-width="1" style="display:none"/>'
        f'<rect class="overlay" x="{left}" y="{top}" width="{plot_w}" height="{plot_h}" '
        'fill="transparent"/></svg>'
    )
    payload = {
        "x0": left if count > 1 else left + plot_w / 2,
        "step": step or 1,
        "series": [{"key": key, "label": label} for key, label, _ in series],
        "rows": [
            {"date": str(row["date"]), **{key: float(_num(row[key])) for key, *_ in series}}
            for row in daily
        ],
    }
    data_json = json.dumps(payload).replace("<", "\\u003c")
    legend = "".join(
        f'<span><i class="swatch" style="background:{colour}"></i>{escape(label)}</span>'
        for _, label, colour in series
    )
    return (
        f'<div class="legend">{legend}</div>'
        f'<div class="chart" data-line-chart>{"".join(parts)}'
        f'<div class="tooltip" role="status"></div>'
        f'<script type="application/json">{data_json}</script></div>'
    )


def _bar_chart(products: list[dict], currency: str) -> str:
    top = [item for item in products if _num(item["commission_total"]) > 0][:10]
    if not top:
        return '<p class="muted">Belum ada komisi pada periode ini.</p>'
    width, row_h, label_w, value_w = 1040, 30, 300, 90
    height = row_h * len(top) + 8
    plot_w = width - label_w - value_w
    top_value = max(_num(item["commission_total"]) for item in top)
    parts = [f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="Produk teratas menurut komisi">']
    for index, item in enumerate(top):
        name = item["product_name"] or item["shop_product_id"] or "produk tanpa nama"
        short = name if len(name) <= 44 else name[:43] + "…"
        bar_w = max(2.0, float(_num(item["commission_total"]) / top_value) * plot_w)
        y = index * row_h + 4
        tip = escape(
            f"<b>{escape(name)}</b><div><span>Komisi total</span><span>{money(item['commission_total'], currency)}</span></div>"
            f"<div><span>Komisi iklan</span><span>{money(item['revenue_ads'], currency)}</span></div>"
            f"<div><span>Pesanan</span><span>{item['orders']}</span></div>",
            quote=True,
        )
        parts.append(
            f'<g data-tip="{tip}">'
            f'<rect x="0" y="{y}" width="{width}" height="{row_h}" fill="transparent"/>'
            f'<text class="tick" x="{label_w - 10}" y="{y + row_h / 2 + 4}" text-anchor="end">{escape(short)}</text>'
            f'<rect x="{label_w}" y="{y + 6}" width="{bar_w:.1f}" height="{row_h - 12}" rx="4" '
            'fill="var(--series-1)"/>'
            f'<text class="end-label" x="{label_w + bar_w + 8:.1f}" y="{y + row_h / 2 + 4}">'
            f'{_compact(_num(item["commission_total"]))}</text></g>'
        )
    parts.append("</svg>")
    return f'<div class="chart" data-bar-chart>{"".join(parts)}<div class="tooltip" role="status"></div></div>'


def _table(headers: list[tuple[str, bool]], rows: list[list[str]]) -> str:
    head = "".join(f'<th{" class=num" if numeric else ""}>{escape(title)}</th>' for title, numeric in headers)
    body = "".join(
        "<tr>" + "".join(
            f'<td{" class=num" if headers[index][1] else ""}>{cell}</td>' for index, cell in enumerate(row)
        ) + "</tr>"
        for row in rows
    )
    return f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'


def render_dashboard(data: dict, *, generated_at: str) -> str:
    currency = data["currency"]
    kpis = data["kpis"]
    period = data["period"]
    attribution = data["attribution"]

    def tile(label: str, value: str, note: str = "") -> str:
        note_html = f'<div class="note">{escape(note)}</div>' if note else ""
        return (
            f'<div class="tile"><div class="label">{escape(label)}</div>'
            f'<div class="value">{escape(value)}</div>{note_html}</div>'
        )

    tiles = "".join([
        tile("Komisi total", money(kpis["commission_total"], currency), f"{kpis['orders']} pesanan"),
        tile("Komisi iklan", money(kpis["commission_ads"], currency), "Sub ID iklan"),
        tile("Komisi non-iklan", money(kpis["commission_non_ads"], currency), "organik / tak diketahui"),
        tile("Spend iklan", money(kpis["spend"], currency)),
        tile("Net profit iklan", money(kpis["net_profit_ads"], currency),
             f"ROAS {kpis['roas_ads']}" if kpis["roas_ads"] is not None else "ROAS –"),
        tile("Net bisnis", money(kpis["net_profit_business"], currency), "semua komisi − semua spend"),
    ])

    if data["alerts"]:
        items = "".join(
            f'<li><span class="badge {escape(alert["severity"])}">'
            f'{escape(_SEVERITY_LABEL[alert["severity"]])}</span><span>{escape(alert["message"])}</span></li>'
            for alert in data["alerts"]
        )
        alerts_html = f'<ul class="alerts">{items}</ul>'
    else:
        alerts_html = '<p class="ok">✓ Tidak ada alert pada periode ini.</p>'

    daily_rows = [
        [escape(str(row["date"])), money(row["spend"], currency),
         money(row["commission_ads"], currency), money(row["commission_non_ads"], currency)]
        for row in data["daily"]
    ]
    product_rows = [
        [
            str(item["rank"]),
            escape(item["product_name"] or item["shop_product_id"] or "–"),
            money(item["commission_total"], currency),
            money(item["revenue_ads"], currency),
            money(item["revenue_non_ads"], currency),
            str(item["orders"]),
            money(item["spend"], currency),
            money(item["net_profit"], currency),
            escape(str(item["roas"])) if item["roas"] is not None else "–",
            escape(_DECISION_LABEL.get(item["decision"], "–")),
        ]
        for item in data["products"]
    ]
    campaign_rows = [
        [
            escape(campaign["campaign_name"] or "–"),
            escape(campaign["meta_campaign_id"]),
            escape(campaign["status"] or "–"),
            "ya" if campaign["mapped"] else "belum",
            money(campaign["daily_budget"], currency),
            money(campaign["spend"], currency),
            money(campaign["avg_daily_spend"], currency),
            escape(str(campaign["last_spend_date"] or "–")),
        ]
        for campaign in data["campaigns"]
    ]
    channel_names = {"ads": "Iklan (Sub ID)", "organic": "Organik", "unknown": "Tak diketahui"}
    channel_rows = [
        [escape(channel_names.get(name, name)), str(values["orders"]), money(values["revenue"], currency)]
        for name, values in data["channels"].items()
    ]
    caps = data["caps"]
    notes = "".join(f"<li>{escape(note)}</li>" for note in data["notes"])

    return f"""<!DOCTYPE html>
<html lang="id">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Hermes — Dashboard {escape(str(period['start_date']))} s/d {escape(str(period['end_date']))}</title>
<style>{_STYLE}</style>
</head>
<body>
<div class="viz-root">
<main>
<header>
<h1>Dashboard Hermes Affiliate</h1>
<p class="sub">Periode {escape(str(period['start_date']))} s/d {escape(str(period['end_date']))} ·
atribusi <b>{escape(attribution['mode'])}</b> (prefix Sub ID iklan “{escape(attribution['ads_sub_id_prefix'])}”) ·
dibuat {escape(generated_at)} · data staging, hanya-baca</p>
<p class="sub">{escape(freshness_line(data.get("freshness")))}</p>
</header>

<section class="tiles" aria-label="Ringkasan">{tiles}</section>

<section class="card">
<h2>Alert</h2>
<p class="sub">Batas kebijakan: {money(caps['max_campaign_daily'], currency)}/hari per kampanye,
{money(caps['max_account_daily'], currency)}/hari per akun.</p>
{alerts_html}
</section>

<section class="card">
<h2>Spend iklan dan komisi per hari ({escape(currency)})</h2>
<p class="sub">Komisi menurut tanggal pesanan; pesanan batal tidak dihitung. Komisi hari-hari terakhir bisa belum lengkap.</p>
{_line_chart(data['daily'])}
<details><summary>Tampilkan sebagai tabel</summary>
{_table([("Tanggal", False), ("Spend iklan", True), ("Komisi iklan", True), ("Komisi non-iklan", True)], daily_rows)}
</details>
</section>

<section class="card">
<h2>10 produk teratas menurut komisi total</h2>
<p class="sub">Komisi iklan + non-iklan, pesanan tidak batal.</p>
{_bar_chart(data['products'], currency)}
</section>

<section class="card">
<h2>Ranking produk</h2>
<p class="sub">Net profit, ROAS, dan rekomendasi hanya untuk produk yang diiklankan; rekomendasi bersifat saran.</p>
{_table([("#", True), ("Produk", False), ("Komisi total", True), ("Komisi iklan", True),
         ("Komisi non-iklan", True), ("Pesanan", True), ("Spend", True), ("Net iklan", True),
         ("ROAS", True), ("Rekomendasi", False)], product_rows)
 if product_rows else '<p class="muted">Belum ada produk dengan komisi atau spend.</p>'}
</section>

<section class="card">
<h2>Monitoring kampanye</h2>
<p class="sub">Kampanye aktif atau yang mengeluarkan biaya pada periode ini.</p>
{_table([("Kampanye", False), ("ID Meta", False), ("Status", False), ("Dipetakan", False),
         ("Budget harian", True), ("Spend periode", True), ("Rata-rata/hari", True), ("Spend terakhir", False)],
        campaign_rows)
 if campaign_rows else '<p class="muted">Belum ada kampanye aktif atau spend pada periode ini.</p>'}
</section>

<section class="card">
<h2>Sumber komisi</h2>
{_table([("Channel", False), ("Pesanan", True), ("Komisi", True)], channel_rows)}
</section>

<footer><ul>{notes}</ul></footer>
</main>
</div>
<script>{_SCRIPT}</script>
</body>
</html>
"""
