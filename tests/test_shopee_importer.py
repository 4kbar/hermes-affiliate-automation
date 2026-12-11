from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.dialects import postgresql
from sqlalchemy.orm import Session

from src.affiliate_automation.models import AffiliateCommission, AffiliateProduct, Base
from src.affiliate_automation.services.shopee_ingestion import upsert_commission_report
from src.affiliate_automation.shopee.importer import (
    ShopeeReportError,
    parse_commission_report,
)


def test_parse_csv_with_indonesian_headers_and_amount_format():
    content = (
        "ID Pesanan;Nama Produk;Tanggal Pesanan;Status Komisi;Komisi Estimasi;"
        "Komisi Final;Mata Uang\n"
        "ORD-1;Produk A;09/12/2026;valid;Rp 1.234,50;1200,00;idr\n"
    ).encode("utf-8")

    rows = parse_commission_report(content, "official-export.csv")

    assert len(rows) == 1
    assert rows[0].order_ref == "ORD-1"
    assert rows[0].product_name == "Produk A"
    assert rows[0].order_date == date(2026, 12, 9)
    assert rows[0].estimated_commission == Decimal("1234.50")
    assert rows[0].validated_commission == Decimal("1200.00")
    assert rows[0].currency == "IDR"


def test_parse_csv_supports_explicit_column_mapping():
    content = b"Order Number,State,Amount\nORD-2,estimated,15.25\n"
    rows = parse_commission_report(
        content,
        "report.csv",
        column_mapping={
            "order_ref": "Order Number",
            "commission_status": "State",
            "estimated_commission": "Amount",
        },
    )
    assert rows[0].estimated_commission == Decimal("15.25")


def test_parse_csv_rejects_missing_required_column():
    with pytest.raises(ShopeeReportError, match="missing required columns"):
        parse_commission_report(b"Order ID,Status\n1,valid\n", "report.csv")


def test_parse_csv_reports_bad_values_with_row_number():
    content = b"Order ID,Commission Status,Commission\n1,valid,not-money\n"
    with pytest.raises(ShopeeReportError, match="Row 2"):
        parse_commission_report(content, "report.csv")


def test_parse_csv_rejects_duplicate_order_references():
    content = (
        b"Order ID,Commission Status,Commission\n"
        b"ORD-DUP,valid,10.00\nORD-DUP,valid,12.00\n"
    )
    with pytest.raises(ShopeeReportError, match="duplicate order_ref"):
        parse_commission_report(content, "report.csv")


def test_parse_csv_rejects_negative_commission():
    content = b"Order ID,Commission Status,Commission\nORD-1,valid,-10.00\n"
    with pytest.raises(ShopeeReportError, match="cannot be negative"):
        parse_commission_report(content, "report.csv")


def test_parse_csv_rejects_amounts_that_database_would_round():
    content = b"Order ID,Commission Status,Commission\nORD-1,valid,1.2345\n"
    with pytest.raises(ShopeeReportError, match=r"numeric\(14, 2\)"):
        parse_commission_report(content, "report.csv")


def test_parse_xlsx_first_worksheet():
    openpyxl = pytest.importorskip("openpyxl")
    from io import BytesIO

    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.append(["Order ID", "Commission Status", "Commission", "Order Date"])
    sheet.append(["ORD-3", "validated", 55.25, date(2026, 12, 8)])
    stream = BytesIO()
    workbook.save(stream)

    rows = parse_commission_report(stream.getvalue(), "report.xlsx")

    assert rows[0].order_ref == "ORD-3"
    assert rows[0].estimated_commission == Decimal("55.25")
    assert rows[0].order_date == date(2026, 12, 8)


_NATIVE_HEADER = (
    "ID Pemesanan,Status Pesanan,ID Barang,Nama Barange,ID Model,ID Promosi,"
    "Waktu Pemesanan,Total Komisi per Pesanan(Rp),Komisi Bersih Affiliate (Rp),"
    "Status Produk Affiliate\n"
)


def _native(*lines: str) -> bytes:
    return (_NATIVE_HEADER + "".join(line + "\n" for line in lines)).encode("utf-8-sig")


def test_native_shopee_export_keys_each_order_line():
    content = _native(
        "ORD9,Selesai,111,Masker,501,,2026-12-01 10:00:00,1000,900,Selesai",
        "ORD9,Selesai,222,Holder,601,,2026-12-01 10:00:00,500,450,Selesai",
        "ORD9,Selesai,222,Holder,601,77,2026-12-01 10:00:00,100,90,Selesai",
    )

    rows = parse_commission_report(content, "AffiliateCommissionReport.csv")

    assert [row.order_ref for row in rows] == [
        "ORD9/111/501/-", "ORD9/222/601/-", "ORD9/222/601/77",
    ]
    assert rows[0].shop_product_id == "111"
    assert rows[0].product_name == "Masker"
    assert rows[0].order_date == date(2026, 12, 1)


def test_native_shopee_export_uses_net_commission_with_dot_decimals():
    content = _native(
        # "12.345" is twelve rupiah, not twelve thousand.
        "A1,Selesai,1,P,1,,2026-12-01 10:00:00,13.717,12.345,Selesai",
        "A2,Tertunda,1,P,1,,2026-12-01 10:00:00,4316.55,4316.54999,Tertunda",
        "A3,Dibatalkan,1,P,1,,2026-12-01 10:00:00,0,0,Dibatalkan",
    )

    rows = parse_commission_report(content, "report.csv")

    assert rows[0].estimated_commission == Decimal("12.35")
    assert rows[0].validated_commission == Decimal("12.35")
    assert rows[1].estimated_commission == Decimal("4316.55")
    assert rows[1].validated_commission is None
    assert rows[2].commission_status == "Dibatalkan"
    assert rows[2].validated_commission is None


def test_native_shopee_export_rejects_duplicate_lines_and_bad_amounts():
    duplicate = _native(
        "B1,Selesai,1,P,1,,2026-12-01 10:00:00,10,10,Selesai",
        "B1,Selesai,1,P,1,,2026-12-01 10:00:00,10,10,Selesai",
    )
    with pytest.raises(ShopeeReportError, match="duplicate order_ref"):
        parse_commission_report(duplicate, "report.csv")
    for amount in ("1.234,5", "-5", "Rp 10"):
        bad = _native(f"B2,Selesai,1,P,1,,2026-12-01 10:00:00,10,\"{amount}\",Selesai")
        with pytest.raises(ShopeeReportError, match="Row 2"):
            parse_commission_report(bad, "report.csv")


def test_explicit_mapping_overrides_native_shopee_layout():
    content = _native("C1,Selesai,1,P,1,,2026-12-01 10:00:00,10,9,Selesai")

    rows = parse_commission_report(
        content,
        "report.csv",
        column_mapping={
            "order_ref": "ID Pemesanan",
            "commission_status": "Status Pesanan",
            "estimated_commission": "Total Komisi per Pesanan(Rp)",
        },
    )

    assert rows[0].order_ref == "C1"
    assert rows[0].estimated_commission == Decimal("10")
    assert rows[0].validated_commission is None


def test_commission_upsert_is_idempotent_and_preserves_product_mapping():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(
        engine,
        tables=[AffiliateProduct.__table__, AffiliateCommission.__table__],
    )
    try:
        with Session(engine) as session, session.begin():
            product = AffiliateProduct(product_name="Product", shop_product_id="SHOP-1")
            session.add(product)
            session.flush()

            initial = parse_commission_report(
                b"Order ID,Commission Status,Commission,Product ID\n"
                b"ORD-1,estimated,10.00,SHOP-1\n",
                "report.csv",
            )
            assert upsert_commission_report(session, initial) == 1

            update = parse_commission_report(
                b"Order ID,Commission Status,Commission,Validated Commission\n"
                b"ORD-1,validated,12.50,11.25\n",
                "report.csv",
            )
            assert upsert_commission_report(session, update) == 1
            session.flush()

            assert session.scalar(select(func.count()).select_from(AffiliateCommission)) == 1
            stored = session.scalar(
                select(AffiliateCommission).where(AffiliateCommission.order_ref == "ORD-1")
            )
            assert stored is not None
            assert stored.product_id == product.id
            assert stored.estimated_commission == Decimal("12.50")
            assert stored.validated_commission == Decimal("11.25")
            assert stored.commission_status == "validated"
    finally:
        engine.dispose()


def test_commission_upsert_compiles_postgresql_conflict_target():
    from src.affiliate_automation.shopee.importer import CommissionReportRow

    class CompileOnlySession:
        bind = SimpleNamespace(
            dialect=SimpleNamespace(name="postgresql"),
            url=SimpleNamespace(database="hermes_affiliate_staging"),
        )

        def __init__(self):
            self.compiled = []

        def get_bind(self):
            return self.bind

        def execute(self, statement):
            self.compiled.append(str(statement.compile(dialect=postgresql.dialect())))

    session = CompileOnlySession()
    row = CommissionReportRow(
        row_number=2,
        order_ref="ORD-PG",
        commission_status="estimated",
        estimated_commission=Decimal("20.00"),
    )

    assert upsert_commission_report(session, [row]) == 1
    assert len(session.compiled) == 1
    assert "ON CONFLICT (order_ref) DO UPDATE" in session.compiled[0]


@pytest.mark.parametrize("database", ["hermes_affiliate", "postgres", None])
def test_commission_upsert_refuses_non_staging_postgresql_before_writing(database):
    from src.affiliate_automation.services.shopee_ingestion import ShopeeIngestionError
    from src.affiliate_automation.shopee.importer import CommissionReportRow

    class RecordingSession:
        bind = SimpleNamespace(
            dialect=SimpleNamespace(name="postgresql"),
            url=SimpleNamespace(database=database),
        )

        def __init__(self):
            self.statements = []

        def get_bind(self):
            return self.bind

        def execute(self, statement):
            self.statements.append(statement)

    session = RecordingSession()
    row = CommissionReportRow(
        row_number=2,
        order_ref="ORD-PROD",
        commission_status="estimated",
        estimated_commission=Decimal("20.00"),
    )

    with pytest.raises(ShopeeIngestionError, match="restricted to hermes_affiliate_staging"):
        upsert_commission_report(session, [row])
    with pytest.raises(ShopeeIngestionError, match="restricted to hermes_affiliate_staging"):
        upsert_commission_report(session, [])
    assert session.statements == []


def test_native_shopee_export_keeps_platform_and_sub_ids():
    header = _NATIVE_HEADER.rstrip("\n") + ",Tag_link1,Tag_link2,Tag_link3,Tag_link4,Tag_link5,Platform\n"
    content = (
        header
        + "S1,Selesai,1,P,1,,2026-12-01 10:00:00,10,10,Selesai,meta_c1,,adset2,,,Others\n"
        + "S2,Selesai,1,P,2,,2026-12-01 10:00:00,10,10,Selesai,,,,,,Shopeevideo-Shopee\n"
    ).encode("utf-8-sig")

    rows = parse_commission_report(content, "report.csv")

    assert (rows[0].sub_ids, rows[0].traffic_channel) == ("meta_c1,adset2", "Others")
    assert (rows[1].sub_ids, rows[1].traffic_channel) == (None, "Shopeevideo-Shopee")


def test_generic_report_reads_platform_and_sub_id_columns():
    rows = parse_commission_report(
        b"Order ID,Commission Status,Commission,Platform,Sub ID\nG1,valid,5,Facebook,meta_c9\n",
        "report.csv",
    )
    assert (rows[0].traffic_channel, rows[0].sub_ids) == ("Facebook", "meta_c9")


def test_commission_upsert_stores_source_and_keeps_it_when_missing():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[AffiliateProduct.__table__, AffiliateCommission.__table__])
    try:
        with Session(engine) as session, session.begin():
            tagged = parse_commission_report(
                b"Order ID,Commission Status,Commission,Platform,Sub ID\nU1,estimated,5,Others,meta_c1\n",
                "report.csv",
            )
            upsert_commission_report(session, tagged)
            untagged = parse_commission_report(
                b"Order ID,Commission Status,Commission\nU1,validated,6\n", "report.csv",
            )
            upsert_commission_report(session, untagged)
            session.flush()
            stored = session.scalar(select(AffiliateCommission))
            assert (stored.traffic_channel, stored.sub_ids) == ("Others", "meta_c1")
            assert stored.estimated_commission == Decimal("6")
    finally:
        engine.dispose()
