from datetime import date

from mcp.server.mcpserver.exceptions import ToolError

from src.affiliate_automation.agent_tools.daily_digest import build_digest, main


def product(name, decision, roas, net, attribution="single_campaign"):
    return {
        "product_name": name, "shop_product_id": name.upper(), "attribution": attribution,
        "roas": roas, "net_profit": net,
        "recommendation": {"decision": decision} if attribution != "no_campaign" else None,
    }


def report(*products, unmapped=None):
    return {
        "period": {"start_date": "2026-12-03", "end_date": "2026-12-09"},
        "currency": "IDR",
        "totals": {"spend": "180000.00", "revenue": "300000.00", "net_profit": "120000.00", "roas": "1.6667"},
        "products": list(products),
        "unmapped_campaigns": {"meta_campaign_ids": unmapped or [], "spend": "15000.00"},
    }


def test_full_digest_lists_every_advertised_product():
    message = build_digest(report(
        product("Kettle", "scale", "1.6667", "120000.00"),
        product("Organic", None, None, "5000.00", attribution="no_campaign"),
    ))

    assert "Spend IDR 180.000 · Komisi IDR 300.000 · Net IDR 120.000 · ROAS 1.6667" in message
    assert "• Kettle: SCALE — ROAS 1.6667, net IDR 120.000" in message
    assert "Organic" not in message
    assert message.endswith("tidak ada iklan yang diubah.")


def test_alerts_only_is_silent_when_everything_is_fine():
    assert build_digest(report(product("Kettle", "scale", "1.6667", "120000.00")), alerts_only=True) == ""


def test_alerts_only_reports_stop_and_losses():
    message = build_digest(report(
        product("Kettle", "scale", "1.6667", "120000.00"),
        product("Blender", "stop", "0.5000", "-50000.00"),
        product("Fan", "insufficient_data", "0.8000", "-1000.00"),
    ), alerts_only=True)

    assert "Blender: STOP" in message and "net IDR -50.000" in message
    assert "Fan: INSUFFICIENT_DATA" in message  # losing money
    assert "Kettle" not in message


def test_unmapped_campaigns_are_called_out():
    message = build_digest(report(unmapped=["3001", "3002"]))

    assert "2 kampanye belum dipetakan" in message
    assert "Belum ada produk beriklan" in message


class FakeTools:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    def profit_report(self, start_date, end_date):
        self.calls.append((start_date, end_date))
        if self.error:
            raise self.error
        return self.result


def test_main_uses_last_complete_days(capsys):
    tools = FakeTools(result=report(product("Kettle", "scale", "1.6667", "120000.00")))

    code = main(["--days", "7"], tools=tools, today=date(2026, 12, 10))

    assert code == 0
    assert tools.calls == [("2026-12-03", "2026-12-09")]
    assert "Kettle" in capsys.readouterr().out


def test_main_alerts_only_prints_nothing_on_quiet_day(capsys):
    tools = FakeTools(result=report(product("Kettle", "scale", "1.6667", "120000.00")))

    assert main(["--alerts-only"], tools=tools, today=date(2026, 12, 10)) == 0
    assert capsys.readouterr().out == ""


def test_main_failure_exits_nonzero_with_safe_message(capsys):
    tools = FakeTools(error=ToolError("Report access is restricted to the staging database."))

    assert main([], tools=tools, today=date(2026, 12, 10)) == 1
    assert "restricted to the staging database" in capsys.readouterr().err


def test_digest_shows_non_ads_commission_and_warnings():
    data = report(product("Kettle", "maintain", "1.2000", "20000.00"))
    data["channels"] = {
        "ads": {"orders": 1, "revenue": "100000.00"},
        "organic": {"orders": 3, "revenue": "250000.50"},
        "unknown": {"orders": 1, "revenue": "50000.00"},
    }
    data["warnings"] = ["Tag the affiliate links used in ads."]

    message = build_digest(data)

    assert "Komisi non-iklan (organik/tak diketahui): IDR 300.000" in message
    assert "Perhatian: Tag the affiliate links used in ads." in message
