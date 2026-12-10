import asyncio
from types import SimpleNamespace

import pytest
from sqlalchemy.dialects import postgresql

from src.affiliate_automation.services.meta_ingestion import (
    MetaIngestionError,
    _all_pages,
    sync_meta_campaign_insights,
)


class FakeMetaClient:
    def __init__(self, campaigns=None, insights=None, ads=None, ad_insights=None):
        self.campaigns = campaigns if campaigns is not None else []
        self.insights = insights if insights is not None else {}
        self.ads = ads if ads is not None else []
        self.ad_insights = ad_insights if ad_insights is not None else {}
        self.insight_calls = []

    async def get_account(self):
        return {"currency": "IDR"}

    async def list_campaigns(self, limit=25, after=None):
        return {"data": self.campaigns}

    async def get_campaign_insights(self, campaign_id, limit=25, after=None, date_preset="last_7d"):
        self.insight_calls.append((campaign_id, date_preset, after))
        return {"data": self.insights.get(campaign_id, [])}

    async def list_ads(self, limit=25, after=None):
        return {"data": self.ads}

    async def get_ad_insights(self, ad_id, limit=25, after=None, date_preset="last_7d"):
        return {"data": self.ad_insights.get(ad_id, [])}


class FakeSession:
    def __init__(self, database="hermes_affiliate_staging"):
        self.bind = SimpleNamespace(
            dialect=SimpleNamespace(name="postgresql"),
            url=SimpleNamespace(database=database),
        )
        self.statements = []

    def get_bind(self):
        return self.bind

    def execute(self, statement):
        self.statements.append(statement)
        if len(self.statements) % 2 == 1:
            campaign_values = statement.compile(dialect=postgresql.dialect()).params
            meta_id = campaign_values["meta_campaign_id"]
            return SimpleNamespace(one=lambda: (42, meta_id))
        return SimpleNamespace()


def sample_campaign(campaign_id="1001"):
    return {
        "id": campaign_id,
        "name": "Campaign Alpha",
        "objective": "OUTCOME_TRAFFIC",
        "status": "PAUSED",
    }


def sample_insight(campaign_id="1001", day="2026-12-08"):
    return {
        "campaign_id": campaign_id,
        "date_start": day,
        "date_stop": day,
        "spend": "1250.50",
        "impressions": "1000",
        "clicks": "25",
        "ctr": "2.5",
        "cpc": "50.02",
        "cpm": "1250.50",
    }


def test_meta_ingestion_upserts_campaign_and_daily_performance_idempotently():
    session = FakeSession()
    client = FakeMetaClient(
        campaigns=[sample_campaign()],
        insights={"1001": [sample_insight()]},
    )

    first = asyncio.run(sync_meta_campaign_insights(session, client))
    second = asyncio.run(sync_meta_campaign_insights(session, client))

    assert first == second == {"campaigns": 1, "performance_rows": 1}
    assert len(session.statements) == 4
    sql = [str(statement.compile(dialect=postgresql.dialect())).upper() for statement in session.statements]
    assert all("ON CONFLICT" in statement for statement in sql)
    assert "COALESCE(" in sql[1]
    assert "META_AD_ID" in sql[1]
    assert client.insight_calls == [
        ("1001", "last_7d", None),
        ("1001", "last_7d", None),
    ]


def test_meta_ingestion_empty_account_does_not_write():
    session = FakeSession()
    result = asyncio.run(sync_meta_campaign_insights(session, FakeMetaClient()))

    assert result == {"campaigns": 0, "performance_rows": 0}
    assert session.statements == []


def test_meta_ingestion_refuses_non_staging_database_before_api_call():
    session = FakeSession(database="hermes_affiliate")

    with pytest.raises(MetaIngestionError, match="restricted to hermes_affiliate_staging"):
        asyncio.run(sync_meta_campaign_insights(session, FakeMetaClient()))


def test_meta_ingestion_validates_all_insights_before_database_writes():
    session = FakeSession()
    client = FakeMetaClient(
        campaigns=[sample_campaign()],
        insights={"1001": [sample_insight(day="2026-12-08"), sample_insight(day="2026-12-08")]},
    )

    with pytest.raises(MetaIngestionError, match="duplicate daily insight"):
        asyncio.run(sync_meta_campaign_insights(session, client))
    assert session.statements == []


def test_meta_ad_ingestion_is_staging_only_and_upserts_daily_ad_rows():
    from src.affiliate_automation.services.meta_ingestion import sync_meta_ad_insights

    session = FakeSession()
    client = FakeMetaClient(
        campaigns=[sample_campaign()],
        ads=[{"id": "7001", "campaign_id": "1001"}],
        ad_insights={"7001": [{**sample_insight(), "ad_id": "7001"}]},
    )

    first = asyncio.run(sync_meta_ad_insights(session, client))
    second = asyncio.run(sync_meta_ad_insights(session, client))

    assert first == second == {"campaigns": 1, "ads": 1, "performance_rows": 1}
    assert len(session.statements) == 4
    sql = [str(statement.compile(dialect=postgresql.dialect())).upper() for statement in session.statements]
    assert all("ON CONFLICT" in statement for statement in sql)
    assert "COALESCE(" in sql[1] and "META_AD_ID" in sql[1]
    assert "7001" in str(session.statements[1].compile(dialect=postgresql.dialect()).params.values())


def test_meta_ad_ingestion_rejects_bad_reference_before_database_writes():
    from src.affiliate_automation.services.meta_ingestion import sync_meta_ad_insights

    session = FakeSession()
    client = FakeMetaClient(
        campaigns=[sample_campaign()],
        ads=[{"id": "7001", "campaign_id": "9999"}],
    )

    with pytest.raises(MetaIngestionError, match="outside the account snapshot"):
        asyncio.run(sync_meta_ad_insights(session, client))
    assert session.statements == []


def test_meta_pagination_uses_cursor_and_rejects_repeated_cursor():
    calls = []

    async def valid_fetch(limit, after):
        calls.append(after)
        if after is None:
            return {"data": [{"id": "1"}], "paging": {"has_more": True, "cursors": {"after": "next"}}}
        return {"data": [{"id": "2"}], "paging": {"has_more": False}}

    assert asyncio.run(_all_pages(valid_fetch)) == [{"id": "1"}, {"id": "2"}]
    assert calls == [None, "next"]

    async def repeated_fetch(limit, after):
        return {"data": [], "paging": {"has_more": True, "cursors": {"after": "same"}}}

    with pytest.raises(MetaIngestionError, match="invalid or repeated"):
        asyncio.run(_all_pages(repeated_fetch))


@pytest.mark.parametrize(
    "invalid_insight",
    [
        {**sample_insight(), "spend": "NaN"},
        {**sample_insight(), "clicks": "1.2"},
        {**sample_insight(), "date_stop": "2026-12-09"},
    ],
)
def test_meta_ingestion_rejects_invalid_metric_rows_before_writes(invalid_insight):
    session = FakeSession()
    client = FakeMetaClient(campaigns=[sample_campaign()], insights={"1001": [invalid_insight]})

    with pytest.raises(MetaIngestionError):
        asyncio.run(sync_meta_campaign_insights(session, client))
    assert session.statements == []


def test_meta_ad_ingestion_refuses_non_staging_database_before_api_call():
    from src.affiliate_automation.services.meta_ingestion import sync_meta_ad_insights

    class ExplodingClient(FakeMetaClient):
        async def get_account(self):
            raise AssertionError("Meta must not be called for a non-staging target")

    session = FakeSession(database="hermes_affiliate")

    with pytest.raises(MetaIngestionError, match="restricted to hermes_affiliate_staging"):
        asyncio.run(sync_meta_ad_insights(session, ExplodingClient()))
    assert session.statements == []


def test_meta_pagination_stops_after_page_limit():
    from src.affiliate_automation.meta.client import MetaResponseError, collect_pages

    calls = []

    async def endless_fetch(limit, after):
        calls.append(after)
        if len(calls) > 1001:
            raise AssertionError("pagination limit was not enforced")
        return {"data": [], "paging": {"has_more": True, "cursors": {"after": f"c{len(calls)}"}}}

    with pytest.raises(MetaResponseError, match="exceeded the 3-page limit"):
        asyncio.run(collect_pages(endless_fetch, max_pages=3))
    assert len(calls) == 3

    calls.clear()
    with pytest.raises(MetaIngestionError, match="page limit"):
        asyncio.run(_all_pages(endless_fetch))
