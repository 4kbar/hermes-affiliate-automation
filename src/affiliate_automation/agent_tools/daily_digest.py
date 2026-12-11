"""Daily profit digest for a Hermes cron job in no-agent mode.

Prints a short plain-text summary of the last N complete days (default 7,
ending yesterday because Shopee commissions arrive late). With
``--alerts-only`` it prints nothing unless a product is recommended to stop or
is losing money, so Hermes stays silent on quiet days. Read-only: it reuses the
staging-only profit tool and never changes ads or data.

Exit codes: 0 success (empty output = nothing to report), 1 failure (Hermes
delivers an error alert).
"""

import argparse
import sys
from datetime import date, timedelta
from decimal import Decimal

from mcp.server.mcpserver.exceptions import ToolError

from src.affiliate_automation.agent_tools.server import HermesTools


def _money(value: str | None, currency: str | None) -> str:
    if value is None:
        return "-"
    amount = Decimal(value).quantize(Decimal("1"))
    return f"{currency or ''} {amount:,}".strip().replace(",", ".")


def _needs_attention(product: dict) -> bool:
    decision = (product.get("recommendation") or {}).get("decision")
    net = product.get("net_profit")
    return decision == "stop" or (net is not None and Decimal(net) < 0)


def build_digest(report: dict, *, alerts_only: bool = False) -> str:
    """Render the profit report as a short message; '' when nothing to say."""
    currency = report.get("currency")
    products = [p for p in report.get("products", []) if p.get("attribution") != "no_campaign"]
    flagged = [p for p in products if _needs_attention(p)]
    if alerts_only and not flagged:
        return ""

    period = report["period"]
    totals = report["totals"]
    lines = [
        f"Hermes — profit {period['start_date']} s/d {period['end_date']}",
        f"Spend {_money(totals['spend'], currency)} · Komisi {_money(totals['revenue'], currency)}"
        f" · Net {_money(totals['net_profit'], currency)} · ROAS {totals['roas'] or '-'}",
    ]
    channels = report.get("channels") or {}
    non_ads = [channels[name] for name in ("organic", "unknown") if name in channels]
    if non_ads and any(item["orders"] for item in non_ads):
        non_ads_revenue = sum((Decimal(str(item["revenue"])) for item in non_ads), Decimal("0"))
        lines.append(
            f"Komisi non-iklan (organik/tak diketahui): {_money(non_ads_revenue, currency)}"
            " — tidak dihitung dalam ROAS."
        )
    shown = flagged if alerts_only else products
    for product in shown:
        recommendation = product.get("recommendation") or {}
        name = product.get("product_name") or product.get("shop_product_id") or "produk tanpa nama"
        lines.append(
            f"• {name}: {recommendation.get('decision', '-').upper()} — ROAS {product['roas'] or '-'},"
            f" net {_money(product['net_profit'], currency)}"
        )
    if not shown:
        lines.append("Belum ada produk beriklan dalam periode ini.")
    unmapped = report.get("unmapped_campaigns", {})
    if unmapped.get("meta_campaign_ids"):
        lines.append(
            f"Perhatian: {len(unmapped['meta_campaign_ids'])} kampanye belum dipetakan ke produk"
            f" (spend {_money(unmapped['spend'], currency)})."
        )
    for warning in report.get("warnings") or []:
        lines.append(f"Perhatian: {warning}")
    lines.append("Rekomendasi bersifat saran; tidak ada iklan yang diubah.")
    return "\n".join(lines)


def main(argv: list[str] | None = None, *, tools: HermesTools | None = None, today: date | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print a read-only Hermes profit digest.")
    parser.add_argument("--days", type=int, default=7, choices=range(1, 91), metavar="1-90")
    parser.add_argument("--alerts-only", action="store_true", help="print only when a product needs attention")
    arguments = parser.parse_args(argv)

    end = (today or date.today()) - timedelta(days=1)
    start = end - timedelta(days=arguments.days - 1)
    try:
        report = (tools or HermesTools()).profit_report(start.isoformat(), end.isoformat())
    except ToolError as exc:
        print(f"Hermes digest gagal: {exc}", file=sys.stderr)
        return 1
    message = build_digest(report, alerts_only=arguments.alerts_only)
    if message:
        print(message)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
