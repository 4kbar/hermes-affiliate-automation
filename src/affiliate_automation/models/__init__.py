from datetime import datetime, date
from decimal import Decimal

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Date, DateTime,
    ForeignKey, Index, Integer, Numeric, String, Text,
    UniqueConstraint, JSON, func
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class AffiliateProduct(Base):
    __tablename__ = "affiliate_products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_name: Mapped[str] = mapped_column(String(255), nullable=False)
    shop_product_id: Mapped[str | None] = mapped_column(String(100), unique=True)
    category: Mapped[str | None] = mapped_column(String(100))
    price: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    status: Mapped[str] = mapped_column(String(30), default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AffiliateLink(Base):
    __tablename__ = "affiliate_links"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("affiliate_products.id"), nullable=False)
    platform: Mapped[str] = mapped_column(String(30), default="shopee")
    affiliate_url: Mapped[str] = mapped_column(Text, nullable=False)
    tracking_code: Mapped[str | None] = mapped_column(String(150))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint("product_id", "affiliate_url", name="uq_affiliate_product_url"),
    )


class AdCampaign(Base):
    __tablename__ = "ad_campaigns"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("affiliate_products.id"))
    meta_campaign_id: Mapped[str] = mapped_column(String(100), unique=True, nullable=False)
    campaign_name: Mapped[str] = mapped_column(String(255), nullable=False)
    objective: Mapped[str | None] = mapped_column(String(80))
    status: Mapped[str] = mapped_column(String(40), default="draft")
    daily_budget: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(3), default="IDR")
    start_date: Mapped[date | None] = mapped_column(Date)
    end_date: Mapped[date | None] = mapped_column(Date)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AdPerformance(Base):
    __tablename__ = "ad_performance"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int] = mapped_column(ForeignKey("ad_campaigns.id"), nullable=False)
    meta_ad_id: Mapped[str | None] = mapped_column(String(100))
    report_date: Mapped[date] = mapped_column(Date, nullable=False)
    spend: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    impressions: Mapped[int] = mapped_column(BigInteger, default=0)
    clicks: Mapped[int] = mapped_column(BigInteger, default=0)
    ctr: Mapped[Decimal | None] = mapped_column(Numeric(10, 4))
    cpc: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    cpm: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        CheckConstraint("spend >= 0", name="ck_ad_performance_spend_nonnegative"),
        Index("ix_ad_performance_report_date", "report_date"),
        Index(
            "uq_ad_performance_daily_normalized",
            "campaign_id",
            func.coalesce(meta_ad_id, ""),
            "report_date",
            unique=True,
        ),
    )


class AffiliateCommission(Base):
    __tablename__ = "affiliate_commissions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int | None] = mapped_column(ForeignKey("affiliate_products.id"))
    affiliate_link_id: Mapped[int | None] = mapped_column(ForeignKey("affiliate_links.id"))
    order_ref: Mapped[str] = mapped_column(String(150), unique=True, nullable=False)
    order_date: Mapped[date | None] = mapped_column(Date)
    commission_status: Mapped[str] = mapped_column(String(40), default="estimated")
    estimated_commission: Mapped[Decimal] = mapped_column(Numeric(14, 2), default=0)
    validated_commission: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    currency: Mapped[str] = mapped_column(String(3), default="IDR")
    # Source reported by Shopee (e.g. "Shopeevideo-Shopee") and the link's Sub
    # IDs (Tag_link1..5, comma-joined). Used to separate ad from organic sales.
    traffic_channel: Mapped[str | None] = mapped_column(String(60))
    sub_ids: Mapped[str | None] = mapped_column(String(255))
    imported_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApprovalRequest(Base):
    __tablename__ = "approval_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    campaign_id: Mapped[int | None] = mapped_column(ForeignKey("ad_campaigns.id"))
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    old_budget: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    new_budget: Mapped[Decimal | None] = mapped_column(Numeric(14, 2))
    payload: Mapped[dict | None] = mapped_column(JSON)
    status: Mapped[str] = mapped_column(String(30), default="pending")
    requested_by: Mapped[str] = mapped_column(String(100), default="hermes")
    approved_by: Mapped[str | None] = mapped_column(String(100))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ApprovalAuditLog(Base):
    __tablename__ = "approval_audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    approval_request_id: Mapped[int | None] = mapped_column(ForeignKey("approval_requests.id"))
    event_type: Mapped[str] = mapped_column(String(80), nullable=False)
    actor: Mapped[str] = mapped_column(String(100), nullable=False)
    details: Mapped[dict | None] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
