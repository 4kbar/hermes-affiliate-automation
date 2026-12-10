from src.affiliate_automation.models import (
    AdCampaign,
    AdPerformance,
    AffiliateCommission,
    AffiliateLink,
    AffiliateProduct,
)


def test_daily_performance_has_null_safe_unique_identity_index():
    indexes = {index.name: index for index in AdPerformance.__table__.indexes}
    index = indexes["uq_ad_performance_daily_normalized"]

    assert index.unique is True
    expression = " ".join(str(column) for column in index.expressions).lower()
    assert "campaign_id" in expression
    assert "coalesce" in expression
    assert "meta_ad_id" in expression
    assert "report_date" in expression


def test_existing_model_unique_keys_remain_declared():
    assert AffiliateProduct.__table__.c.shop_product_id.unique is True
    assert AdCampaign.__table__.c.meta_campaign_id.unique is True
    assert AffiliateCommission.__table__.c.order_ref.unique is True
    assert any(
        constraint.name == "uq_affiliate_product_url"
        for constraint in AffiliateLink.__table__.constraints
    )
