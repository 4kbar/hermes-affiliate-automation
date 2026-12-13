import json
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from src.affiliate_automation.models import (
    AdCampaign,
    AdPerformance,
    AffiliateCommission,
    AffiliateProduct,
    ApprovalRequest,
    Base,
)
from src.affiliate_automation.pilot import analysis, cli
from src.affiliate_automation.pilot.definition import (
    Creative,
    PilotDefinition,
    PilotDefinitionError,
    from_dict,
    average_daily_budget,
    load,
    save,
    validate,
)
from src.affiliate_automation.services.ads_control.policy import ControlPolicy

START = date(2026, 12, 1)
POLICY = ControlPolicy()


def pilot(**overrides) -> PilotDefinition:
    values = dict(
        shop_product_id="900", meta_campaign_id="120001", sub_id="metapilot1",
        daily_budget=Decimal("50000"), start_date=START, planned_days=14,
        creative=Creative(source="own", reference="D:/videos/masker.mp4"), created_by="Akbar",
    )
    values.update(overrides)
    return PilotDefinition(**values)


@pytest.fixture
def engine():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


def seed(db, *, spend=(), commissions=(), campaign_status="ACTIVE", budget="50000", approvals=()):
    product = AffiliateProduct(product_name="Masker", shop_product_id="900")
    db.add(product)
    db.flush()
    campaign = AdCampaign(meta_campaign_id="120001", campaign_name="Pilot", product_id=product.id,
                          status=campaign_status, daily_budget=Decimal(budget) if budget else None,
                          currency="IDR")
    db.add(campaign)
    db.flush()
    for offset, amount in enumerate(spend):
        db.add(AdPerformance(campaign_id=campaign.id, report_date=START + timedelta(days=offset),
                             spend=Decimal(amount), impressions=1000, clicks=30))
    for index, (offset, amount, status, sub_ids, validated) in enumerate(commissions):
        db.add(AffiliateCommission(
            order_ref=f"P{index}", product_id=product.id, order_date=START + timedelta(days=offset),
            commission_status=status, estimated_commission=Decimal(amount),
            validated_commission=Decimal(amount) if validated else None,
            sub_ids=sub_ids, traffic_channel="Others",
        ))
    for action, status in approvals:
        db.add(ApprovalRequest(campaign_id=campaign.id, action=action, reason="pilot launch check",
                               status=status, approved_by="Akbar"))
    db.commit()
    return product, campaign


# -- definition ---------------------------------------------------------------


def test_sub_id_must_be_alphanumeric_like_shopee_tags():
    for bad in ("meta_pilot1", "meta-pilot1", "meta pilot1"):
        problems = validate(pilot(sub_id=bad), ads_sub_id_prefix="meta", policy=POLICY)
        assert any("only letters and digits" in p for p in problems), bad
    assert validate(pilot(sub_id="metapilot1"), ads_sub_id_prefix="meta", policy=POLICY) == []


def test_definition_validation_catches_policy_and_rights_problems():
    assert validate(pilot(), ads_sub_id_prefix="meta", policy=POLICY) == []
    problems = validate(
        pilot(sub_id="tiktok1", daily_budget=Decimal("60000"), planned_days=3,
              creative=Creative(source="downloaded", reference="x"), shop_product_id="abc"),
        ads_sub_id_prefix="meta", policy=POLICY,
    )
    text = " ".join(problems)
    for expected in ("ads prefix", "exceeds the policy cap", "planned_days", "'own' or 'licensed'",
                     "creative reference", "numeric Shopee product ID"):
        assert expected in text
    assert any("below the minimum" in p for p in validate(pilot(daily_budget=Decimal("5000")),
                                                          ads_sub_id_prefix="meta", policy=POLICY))


def test_definition_save_load_and_overwrite(tmp_path):
    path = tmp_path / "control" / "pilot.json"
    save(pilot(), path)
    loaded = load(path)
    assert loaded.sub_id == "metapilot1" and loaded.daily_budget == Decimal("50000")
    assert loaded.end_date == date(2026, 12, 14)
    with pytest.raises(PilotDefinitionError, match="--force"):
        save(pilot(), path)
    save(pilot(planned_days=21), path, overwrite=True)
    assert load(path).planned_days == 21
    path.write_text("{not json", encoding="utf-8")
    with pytest.raises(PilotDefinitionError, match="unreadable"):
        load(path)
    with pytest.raises(PilotDefinitionError, match="pilot init"):
        load(tmp_path / "missing.json")


# -- candidates ---------------------------------------------------------------


def test_candidates_rank_by_break_even_cpa_and_filter(engine):
    with Session(engine) as db:
        cheap = AffiliateProduct(product_name="Cheap", shop_product_id="1")
        rich = AffiliateProduct(product_name="Rich", shop_product_id="2")
        risky = AffiliateProduct(product_name="Risky", shop_product_id="3")
        db.add_all([cheap, rich, risky])
        db.flush()
        rows = [(cheap, "2000", "Selesai")] * 30 + [(rich, "15000", "Selesai")] * 12 \
            + [(risky, "20000", "Selesai")] * 10 + [(risky, "0", "Dibatalkan")] * 5
        for index, (product, amount, status) in enumerate(rows):
            db.add(AffiliateCommission(order_ref=f"C{index}", product_id=product.id, order_date=START,
                                       commission_status=status, estimated_commission=Decimal(amount)))
        db.commit()
        result = analysis.pilot_candidates(db, START, START)

    assert [(c["shop_product_id"], c["rank"]) for c in result["candidates"]] == [("2", 1), ("1", 2)]
    assert result["candidates"][0]["break_even_cpa"] == Decimal("15000.00")
    assert result["excluded_products"] == 1  # 33% cancelled


# -- preflight ----------------------------------------------------------------


def _preflight(db, definition=None, **kwargs):
    return analysis.preflight(db, definition or pilot(), policy=POLICY, ads_sub_id_prefix="meta",
                              meta_write_enabled=kwargs.get("meta_write", False),
                              kill_switch_status={"engaged": True})


def test_preflight_no_go_until_human_launch_approval(engine):
    with Session(engine) as db:
        seed(db, approvals=[("resume_campaign", "pending")])
        result = _preflight(db)
    failed = {c["check"] for c in result["checks"] if not c["ok"]}
    assert result["decision"] == "NO-GO"
    assert failed == {"launch_approved_by_human"}


def test_preflight_go_with_approval_and_flags_meta_write(engine):
    with Session(engine) as db:
        seed(db, approvals=[("resume_campaign", "blocked")])
        assert _preflight(db)["decision"] == "GO"
        assert _preflight(db, meta_write=True)["decision"] == "NO-GO"


def test_preflight_reports_missing_campaign_and_budget(engine):
    with Session(engine) as db:
        db.add(AffiliateProduct(product_name="Masker", shop_product_id="900"))
        db.commit()
        result = _preflight(db)
    failed = {c["check"] for c in result["checks"] if not c["ok"]}
    assert {"campaign_ingested", "campaign_mapped", "campaign_budget_recorded",
            "launch_approved_by_human"} <= failed


def test_preflight_account_cap_counts_other_active_campaigns(engine):
    with Session(engine) as db:
        seed(db, approvals=[("resume_campaign", "approved")])
        db.add(AdCampaign(meta_campaign_id="999", campaign_name="Other", status="ACTIVE",
                          daily_budget=Decimal("20000"), currency="IDR"))
        db.commit()
        result = _preflight(db)
    assert result["decision"] == "NO-GO"
    assert not next(c for c in result["checks"] if c["check"] == "account_budget_within_cap")["ok"]


# -- status -------------------------------------------------------------------


def test_status_counts_only_exact_pilot_sub_id(engine):
    with Session(engine) as db:
        seed(db, spend=["40000", "45000"], commissions=[
            (0, "30000", "Tertunda", "metapilot1", False),
            (1, "20000", "Selesai", "METAPILOT1,adset2", True),
            (1, "99000", "Selesai", "metapilot10", True),   # other campaign
            (1, "99000", "Selesai", None, True),             # organic
            (1, "5000", "Dibatalkan", "metapilot1", False),
        ])
        result = analysis.pilot_status(db, pilot(), START + timedelta(days=1), caps=POLICY)

    cumulative = result["cumulative"]
    assert result["day"] == 2
    assert cumulative["orders"] == 2 and cumulative["cancelled_orders"] == 1
    assert cumulative["commission"] == Decimal("50000.00")
    assert cumulative["commission_validated"] == Decimal("20000.00")
    assert cumulative["spend"] == Decimal("85000.00")
    assert result["today"] == {"spend": Decimal("45000.00"), "budget_used_percent": Decimal("90.0000"),
                               "orders": 1, "commission": Decimal("20000.00")}
    assert result["recommended_action"] == "continue"


def test_status_stop_signals(engine):
    with Session(engine) as db:
        seed(db, spend=["50000", "50000", "55000"])
        result = analysis.pilot_status(db, pilot(), START + timedelta(days=2), caps=POLICY)
    codes = [signal["code"] for signal in result["stop_signals"]]
    assert codes == ["over_cap", "no_orders", "roas_below_stop"]
    assert result["recommended_action"] == "pause"


def test_status_planned_end_and_before_start(engine):
    with Session(engine) as db:
        seed(db)
        late = analysis.pilot_status(db, pilot(planned_days=7), START + timedelta(days=7), caps=POLICY)
        assert [s["code"] for s in late["stop_signals"]] == ["planned_end"]
        with pytest.raises(Exception, match="starts on"):
            analysis.pilot_status(db, pilot(), START - timedelta(days=1), caps=POLICY)


# -- evaluate -----------------------------------------------------------------


def _evaluate(engine, **seed_kwargs):
    with Session(engine) as db:
        seed(db, **seed_kwargs)
        return analysis.evaluate(db, pilot(), START + timedelta(days=13), caps=POLICY)


def test_evaluate_stop_when_roas_below_one(engine):
    result = _evaluate(engine, spend=["40000"] * 5,
                       commissions=[(0, "50000", "Selesai", "metapilot1", True)])
    assert result["verdict"] == "stop"


def test_evaluate_waits_for_validation(engine):
    result = _evaluate(engine, spend=["40000"] * 7,
                       commissions=[(day, "70000", "Tertunda", "metapilot1", False) for day in range(7)])
    assert result["verdict"] == "wait_for_validation"


def test_evaluate_scale_up_needs_pause_test(engine):
    commissions = [(day, "70000", "Selesai", "metapilot1", True) for day in range(7)]
    without = _evaluate(engine, spend=["40000"] * 7, commissions=commissions)
    assert without["verdict"] == "continue_testing"
    assert "Not yet: pause test recorded." in without["reasons"]


def test_evaluate_scale_up_candidate_but_cap_blocks_increase(tmp_path):
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db:
            seed(db, spend=["40000"] * 7, campaign_status="PAUSED",
                 commissions=[(day, "70000", "Selesai", "metapilot1", True) for day in range(7)],
                 approvals=[("pause_campaign", "blocked")])
            capped = analysis.evaluate(db, pilot(), START + timedelta(days=13), caps=POLICY)
            room = analysis.evaluate(db, pilot(daily_budget=Decimal("30000")), START + timedelta(days=13),
                                     caps=POLICY)
    finally:
        engine.dispose()
    assert capped["verdict"] == "scale_up_candidate"
    assert capped["pause_test"]["done"] is True
    assert capped["suggested_next_daily_budget"] is None
    assert any("policy cap blocks" in reason for reason in capped["reasons"])
    assert room["suggested_next_daily_budget"] == Decimal("36000")


# -- CLI ----------------------------------------------------------------------


def settings(tmp_path, **overrides):
    values = dict(
        db_name="hermes_affiliate_staging", ads_sub_id_prefix="meta", enable_meta_write=False,
        ads_max_campaign_daily_budget=50000, ads_max_account_daily_budget=50000,
        ads_min_daily_budget=10000, ads_max_budget_increase_pct=20, ads_approval_ttl_hours=24,
        ads_kill_switch_path=str(tmp_path / "kill.json"), pilot_file_path=str(tmp_path / "pilot.json"),
    )
    values.update(overrides)
    return SimpleNamespace(**values)


INIT = ["init", "--shop-product-id", "900", "--campaign-id", "120001", "--sub-id", "metapilot1",
        "--start-date", "2026-12-01", "--creative-source", "own", "--creative-ref", "D:/videos/a.mp4",
        "--actor", "Akbar"]


def test_cli_init_writes_definition_with_policy_budget(tmp_path, capsys):
    config = settings(tmp_path)
    assert cli.main(INIT, settings_obj=config) == 0
    data = json.loads((tmp_path / "pilot.json").read_text(encoding="utf-8"))
    assert data["daily_budget"] == "50000" and data["planned_days"] == 14
    assert cli.main(INIT, settings_obj=config) == 2  # refuses to overwrite
    assert "--force" in capsys.readouterr().err


def test_cli_init_rejects_invalid_definition(tmp_path, capsys):
    argv = INIT[:]
    argv[argv.index("metapilot1")] = "pilot1"
    assert cli.main(argv, settings_obj=settings(tmp_path)) == 2
    assert "ads prefix" in capsys.readouterr().err
    assert not (tmp_path / "pilot.json").exists()


def test_cli_refuses_non_staging_before_connecting(tmp_path, capsys):
    class NoConnect:
        url = SimpleNamespace(database="hermes_affiliate")
        dialect = SimpleNamespace(name="postgresql")

        def connect(self):  # pragma: no cover
            raise AssertionError("connected")

    code = cli.main(["candidates", "--start-date", "2026-12-01", "--end-date", "2026-12-09"],
                    settings_obj=settings(tmp_path, db_name="hermes_affiliate"), engine_obj=NoConnect())
    assert code == 2
    assert "staging" in capsys.readouterr().err


def test_cli_status_exit_code_on_stop_signal(tmp_path, monkeypatch, capsys, engine):
    config = settings(tmp_path)
    save(pilot(), tmp_path / "pilot.json")
    with Session(engine) as db:
        seed(db, spend=["50000", "50000", "50000"])

    def fake_execute(arguments, *, configured_database, engine, summarize):
        with Session(engine_obj) as session:
            return summarize(session, None, None)

    engine_obj = engine
    monkeypatch.setattr(cli, "execute_report", fake_execute)

    code = cli.main(["status", "--date", "2026-12-03"], settings_obj=config, engine_obj=engine)
    assert code == cli.STOP_EXIT_CODE
    assert json.loads(capsys.readouterr().out)["recommended_action"] == "stop"
    assert cli.main(["preflight"], settings_obj=config, engine_obj=engine) == 1  # no launch approval


def test_pause_test_needs_both_approved_request_and_inactive_campaign():
    commissions = [(day, "70000", "Selesai", "metapilot1", True) for day in range(7)]
    for status, approvals in (("PAUSED", []), ("ACTIVE", [("pause_campaign", "blocked")])):
        engine = create_engine("sqlite://")
        Base.metadata.create_all(engine)
        try:
            with Session(engine) as db:
                seed(db, spend=["40000"] * 7, campaign_status=status, commissions=commissions,
                     approvals=approvals)
                result = analysis.evaluate(db, pilot(), START + timedelta(days=13), caps=POLICY)
        finally:
            engine.dispose()
        assert result["pause_test"]["done"] is False, status
        assert result["verdict"] == "continue_testing"


def test_scale_up_needs_minimum_pilot_orders(engine):
    # Strong ROAS from only four orders is not enough evidence to scale.
    result = _evaluate(engine, spend=["40000"] * 7, campaign_status="PAUSED",
                       approvals=[("pause_campaign", "blocked")],
                       commissions=[(day, "150000", "Selesai", "metapilot1", True) for day in range(4)])
    assert result["summary"]["roas_validated"] >= Decimal("1.5")
    assert result["verdict"] == "continue_testing"
    assert "Not yet: ≥ 5 pilot orders." in result["reasons"]


# -- stop thresholds and lifetime budget ---------------------------------------


def total_pilot(**overrides) -> PilotDefinition:
    values = dict(planned_days=7, budget_mode="total", total_budget=Decimal("350000"),
                  daily_budget=Decimal("50000"))
    values.update(overrides)
    return pilot(**values)


def test_default_stop_roas_is_one_point_two(engine):
    # ROAS 1.1 makes a little money, but not enough for fees, tax and returns.
    with Session(engine) as db:
        seed(db, spend=["50000"] * 3, commissions=[(day, "55000", "Selesai", "metapilot1", True) for day in range(3)])
        as_of = START + timedelta(days=2)
        default = analysis.pilot_status(db, pilot(), as_of, caps=POLICY)
        relaxed = analysis.pilot_status(db, pilot(stop_roas=Decimal("1.0")), as_of, caps=POLICY)
        patient = analysis.pilot_status(db, pilot(min_spend_before_stop=Decimal("200000")), as_of, caps=POLICY)
    assert pilot().stop_roas == Decimal("1.2")
    assert [s["code"] for s in default["stop_signals"]] == ["roas_below_stop"]
    assert default["recommended_action"] == "stop"
    assert default["thresholds"]["min_spend_before_stop"] == Decimal("150000")
    assert relaxed["stop_signals"] == [] and patient["stop_signals"] == []


def test_roas_stop_needs_three_spend_days(engine):
    with Session(engine) as db:
        seed(db, spend=["0", "50000", "50000", "50000"], commissions=[(1, "10000", "Selesai", "metapilot1", True)])
        early = analysis.pilot_status(db, pilot(min_spend_before_stop=Decimal("100000")),
                                      START + timedelta(days=2), caps=POLICY)
        later = analysis.pilot_status(db, pilot(min_spend_before_stop=Decimal("100000")),
                                      START + timedelta(days=3), caps=POLICY)
    assert "roas_below_stop" not in [s["code"] for s in early["stop_signals"]]
    assert "roas_below_stop" in [s["code"] for s in later["stop_signals"]]


def test_evaluate_uses_pilot_stop_roas(engine):
    with Session(engine) as db:
        seed(db, spend=["40000"] * 5, commissions=[(day, "44000", "Selesai", "metapilot1", True) for day in range(5)])
        as_of = START + timedelta(days=13)
        default = analysis.evaluate(db, pilot(), as_of, caps=POLICY)
        relaxed = analysis.evaluate(db, pilot(stop_roas=Decimal("1.0")), as_of, caps=POLICY)
    assert default["verdict"] == "stop" and "stop level 1.2" in default["reasons"][0]
    assert relaxed["verdict"] == "continue_testing"


def test_total_budget_tolerates_uneven_days_but_not_the_total(engine):
    with Session(engine) as db:
        seed(db, spend=["80000", "30000", "90000"],
             commissions=[(day, "80000", "Selesai", "metapilot1", True) for day in range(3)])
        lifetime = analysis.pilot_status(db, total_pilot(), START + timedelta(days=2), caps=POLICY)
        daily = analysis.pilot_status(db, pilot(planned_days=7), START + timedelta(days=2), caps=POLICY)
        small = analysis.pilot_status(db, total_pilot(total_budget=Decimal("175000"), daily_budget=Decimal("25000")),
                                      START + timedelta(days=2), caps=POLICY)
    assert lifetime["stop_signals"] == []
    assert lifetime["cumulative"]["budget_limit"] == Decimal("350000")
    assert lifetime["cumulative"]["budget_remaining"] == Decimal("150000.00")
    assert any("pacing" in w for w in lifetime["warnings"])
    assert any("ahead of pace" in w for w in lifetime["warnings"])  # 200k vs 187.5k (1.25 x even pace)
    assert [s["code"] for s in daily["stop_signals"]] == ["over_cap"]
    assert [s["code"] for s in small["stop_signals"]] == ["over_total_budget"]
    assert small["recommended_action"] == "pause"


def test_evaluate_total_mode_gates_and_next_budget(engine):
    with Session(engine) as db:
        # Day 1 is above the policy cap: fine for a lifetime budget whose total holds.
        seed(db, spend=["60000", "20000"] + ["40000"] * 5, campaign_status="PAUSED",
             approvals=[("pause_campaign", "blocked")],
             commissions=[(day, "70000", "Selesai", "metapilot1", True) for day in range(7)])
        definition = total_pilot(total_budget=Decimal("280000"), daily_budget=Decimal("40000"))
        result = analysis.evaluate(db, definition, START + timedelta(days=13), caps=POLICY)
    assert result["verdict"] == "scale_up_candidate"
    assert result["suggested_next_daily_budget"] == Decimal("48000")
    assert result["suggested_next_total_budget"] == Decimal("336000")


def test_total_mode_validation():
    assert validate(total_pilot(), ads_sub_id_prefix="meta", policy=POLICY) == []
    cases = {
        "total_budget is required": total_pilot(total_budget=None),
        "average of total_budget": total_pilot(daily_budget=Decimal("40000")),
        "average daily budget 60000 exceeds": total_pilot(total_budget=Decimal("420000"),
                                                          daily_budget=Decimal("60000")),
        "only used when budget_mode": pilot(total_budget=Decimal("350000")),
        "budget_mode must be": pilot(budget_mode="weekly"),
        "stop_roas must be between": pilot(stop_roas=Decimal("0.8")),
        "min_spend_before_stop must be": pilot(min_spend_before_stop=Decimal("800000")),
    }
    for expected, definition in cases.items():
        problems = " ".join(validate(definition, ads_sub_id_prefix="meta", policy=POLICY))
        assert expected in problems, expected
    assert validate(pilot(stop_roas=Decimal("1.5")), ads_sub_id_prefix="meta", policy=POLICY) == []


def test_old_pilot_file_loads_with_defaults_and_round_trips(tmp_path):
    old = {key: value for key, value in pilot().as_dict().items()
           if key not in ("budget_mode", "total_budget", "stop_roas", "min_spend_before_stop")}
    loaded = from_dict(old)
    assert (loaded.budget_mode, loaded.total_budget, loaded.stop_roas, loaded.min_spend_before_stop) == \
        ("daily", None, Decimal("1.2"), None)
    path = tmp_path / "pilot.json"
    save(total_pilot(min_spend_before_stop=Decimal("120000")), path)
    assert load(path) == total_pilot(min_spend_before_stop=Decimal("120000"), created_at=load(path).created_at)
    with pytest.raises(PilotDefinitionError):
        from_dict({**old, "stop_roas": "NaN"})


def test_cli_init_total_budget_and_thresholds(tmp_path, capsys):
    config = settings(tmp_path)
    argv = INIT + ["--planned-days", "7", "--total-budget", "350000", "--stop-roas", "1.3",
                   "--min-spend-before-stop", "120000"]
    assert cli.main(argv, settings_obj=config) == 0
    data = json.loads((tmp_path / "pilot.json").read_text(encoding="utf-8"))
    assert (data["budget_mode"], data["total_budget"], data["daily_budget"]) == ("total", "350000", "50000")
    assert (data["stop_roas"], data["min_spend_before_stop"]) == ("1.3", "120000")
    too_big = INIT + ["--planned-days", "7", "--total-budget", "420000", "--force"]
    assert cli.main(too_big, settings_obj=config) == 2
    assert "exceeds the policy cap" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        cli.main(INIT + ["--total-budget", "350000", "--daily-budget", "50000"], settings_obj=config)


def test_cli_status_text_format(tmp_path, monkeypatch, capsys, engine):
    config = settings(tmp_path)
    save(total_pilot(), tmp_path / "pilot.json")
    with Session(engine) as db:
        seed(db, spend=["50000"] * 3)

    def fake_execute(arguments, *, configured_database, engine, summarize):
        with Session(engine_obj) as session:
            return summarize(session, None, None)

    engine_obj = engine
    monkeypatch.setattr(cli, "execute_report", fake_execute)
    code = cli.main(["status", "--date", "2026-12-03", "--format", "text"], settings_obj=config, engine_obj=engine)
    out = capsys.readouterr().out
    assert code == cli.STOP_EXIT_CODE
    assert out.startswith("Hermes — pilot hari 3/7 (data s/d 2026-12-03)")
    assert "Spend kumulatif: Rp 150.000 dari Rp 350.000 (sisa Rp 200.000)" in out
    assert "Batas stop: ROAS < 1,20 setelah spend ≥ Rp 150.000" in out
    assert "TINDAKAN: STOP di Ads Manager" in out


def test_uneven_total_budget_keeps_exact_total_and_floors_the_average():
    assert average_daily_budget(Decimal("300000"), 7) == Decimal("42857")
    definition = total_pilot(total_budget=Decimal("300000"), daily_budget=Decimal("42857"))
    assert validate(definition, ads_sub_id_prefix="meta", policy=POLICY) == []
    assert definition.budget_limit == Decimal("300000")
    assert pilot(planned_days=7).budget_limit == Decimal("350000")


def test_pacing_warning_only_beyond_a_quarter_ahead(engine):
    with Session(engine) as db:
        seed(db, spend=["60000", "60000", "60000"])  # 180k vs 150k even pace: 1.2x
        result = analysis.pilot_status(db, total_pilot(), START + timedelta(days=2), caps=POLICY)
    assert not any("ahead of pace" in w for w in result["warnings"])
