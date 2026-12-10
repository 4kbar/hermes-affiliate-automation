"""Map a Meta campaign to the affiliate product it promotes (V1 attribution)."""

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from src.affiliate_automation.models import AdCampaign, AffiliateProduct
from src.affiliate_automation.services.staging_guard import require_staging_or_sqlite


class ProductMappingError(ValueError):
    """Raised when a campaign/product mapping cannot be applied safely."""


def map_campaign_to_product(
    session: Session,
    meta_campaign_id: str,
    shop_product_id: str | None,
) -> dict:
    """Set (or clear, with ``None``) the product of one campaign. Does not commit.

    Both IDs must already exist: campaigns come from Meta ingestion and
    products from ``shopee --create-products``.
    """
    require_staging_or_sqlite(session, ProductMappingError)
    if not meta_campaign_id.isascii() or not meta_campaign_id.isdigit():
        raise ProductMappingError("Campaign ID must be a numeric Meta campaign ID.")

    current = session.execute(
        select(AdCampaign.id, AffiliateProduct.shop_product_id)
        .outerjoin(AffiliateProduct, AffiliateProduct.id == AdCampaign.product_id)
        .where(AdCampaign.meta_campaign_id == meta_campaign_id)
    ).one_or_none()
    if current is None:
        raise ProductMappingError(
            f"Campaign {meta_campaign_id} is not in the database; run Meta ingestion first."
        )
    campaign_pk, previous = current

    product_pk = None
    if shop_product_id is not None:
        product_pk = session.scalar(
            select(AffiliateProduct.id).where(AffiliateProduct.shop_product_id == shop_product_id)
        )
        if product_pk is None:
            raise ProductMappingError(
                f"Product {shop_product_id} is not in the catalog; "
                "import a Shopee report with --create-products first."
            )

    session.execute(
        update(AdCampaign).where(AdCampaign.id == campaign_pk).values(product_id=product_pk)
    )
    return {
        "meta_campaign_id": meta_campaign_id,
        "previous_shop_product_id": previous,
        "shop_product_id": shop_product_id,
    }
