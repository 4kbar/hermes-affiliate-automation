"""Plain-text pilot status for Telegram / cron (Indonesian, like the reports)."""

from decimal import Decimal

from src.affiliate_automation.reporting.monitoring import _rp

ACTION_TEXT = {
    "continue": "LANJUT — tidak ada sinyal stop.",
    "pause": "PAUSE SEKARANG di Ads Manager, lalu catat pause lewat ads_control.",
    "stop": "STOP di Ads Manager (matikan kampanye), lalu catat pause lewat ads_control.",
    "evaluate": "Masa pilot selesai — jalankan 'pilot evaluate'.",
}


def _ratio(value) -> str:
    if value is None:
        return "-"
    return str(Decimal(str(value)).quantize(Decimal("0.01"))).replace(".", ",")


def _percent(value) -> str:
    if value is None:
        return "-"
    return f"{Decimal(str(value)).quantize(Decimal('1'))}%"


def render_status_text(status: dict) -> str:
    total = status["cumulative"]
    today = status["today"]
    thresholds = status["thresholds"]
    mode = "budget total" if total["budget_mode"] == "total" else "budget harian"
    lines = [
        f"Hermes — pilot hari {status['day']}/{status['planned_days']} (data s/d {status['as_of']})",
        f"Kampanye: {status['campaign_status'] or 'belum ada di staging'} · {mode}",
        "",
        f"Spend {status['as_of']}: {_rp(today['spend'])} ({_percent(today['budget_used_percent'])} "
        "dari rata-rata harian)",
        f"Spend kumulatif: {_rp(total['spend'])} dari {_rp(total['budget_limit'])} "
        f"(sisa {_rp(total['budget_remaining'])})",
        f"Pesanan pilot: {total['orders']} (batal {total['cancelled_orders']}) · komisi {_rp(total['commission'])} "
        f"(tervalidasi {_rp(total['commission_validated'])})",
        f"ROAS: {_ratio(total['roas'])} · tervalidasi {_ratio(total['roas_validated'])} · "
        f"net {_rp(total['net_profit'])}",
        f"Batas stop: ROAS < {_ratio(thresholds['stop_roas'])} setelah spend ≥ "
        f"{_rp(thresholds['min_spend_before_stop'])} dan ≥ {thresholds['min_spend_days']} hari",
        "",
        "TINDAKAN: " + ACTION_TEXT.get(status["recommended_action"], status["recommended_action"]),
    ]
    lines += [f"• {signal['message']}" for signal in status["stop_signals"]]
    if status["warnings"]:
        lines.append("")
        lines += [f"⚠ {warning}" for warning in status["warnings"]]
    lines += ["", "Hermes tidak bisa mengubah iklan; semua tindakan dilakukan manual di Ads Manager."]
    return "\n".join(lines)
