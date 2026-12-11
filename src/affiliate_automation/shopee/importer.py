"""Parse official Shopee commission exports without writing to the database."""

from __future__ import annotations

import csv
import io
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Iterable


MAX_REPORT_BYTES = 20 * 1024 * 1024


class ShopeeReportError(ValueError):
    """Raised when a Shopee report is unsupported or fails validation."""


@dataclass(frozen=True)
class CommissionReportRow:
    row_number: int
    order_ref: str
    commission_status: str
    estimated_commission: Decimal
    product_name: str | None = None
    shop_product_id: str | None = None
    order_date: date | None = None
    validated_commission: Decimal | None = None
    currency: str = "IDR"
    traffic_channel: str | None = None
    sub_ids: str | None = None


_ALIASES = {
    "order_ref": {"orderref", "orderid", "orderreference", "idpesanan", "nomorpesanan", "nopesanan"},
    "commission_status": {"commissionstatus", "statuskomisi", "statuskomisi"},
    "estimated_commission": {"estimatedcommission", "commission", "komisiestimasi", "komisi"},
    "validated_commission": {"validatedcommission", "finalcommission", "komisivalidasi", "komisifinal"},
    "product_name": {"productname", "itemname", "namaproduk", "namaitem"},
    "shop_product_id": {"shopproductid", "productid", "idproduk", "idprodukshop"},
    "order_date": {"orderdate", "ordercreatedat", "tanggalpesanan", "waktupesanan"},
    "currency": {"currency", "matauang"},
    "traffic_channel": {"platform", "channel", "trafficchannel", "saluran"},
    "sub_ids": {"subid", "subids"},
}
_REQUIRED_FIELDS = {"order_ref", "commission_status", "estimated_commission"}
_ALL_FIELDS = set(_ALIASES)

# Native "AffiliateCommissionReport_*.csv" export from the Shopee Affiliate web
# dashboard (Indonesian). It has one row per order line, so the order ID alone
# is not unique; amounts use a dot decimal separator with up to five decimals
# and no thousands separator. Keys are normalized headers (see _header_key).
_SHOPEE_AFFILIATE_SIGNATURE = {"idpemesanan", "komisibersihaffiliaterp", "statusprodukaffiliate"}
_SHOPEE_AFFILIATE_COLUMNS = {
    "order_ref": "idpemesanan",
    "commission_status": "statusprodukaffiliate",
    # Net of the MCN management fee: what the affiliate actually receives.
    "estimated_commission": "komisibersihaffiliaterp",
    "shop_product_id": "idbarang",
    "order_date": "waktupemesanan",
    "traffic_channel": "platform",
}
# Sub ID columns of the link that produced the order.
_SHOPEE_AFFILIATE_SUB_ID_KEYS = tuple(f"taglink{index}" for index in range(1, 6))
# Shopee spells this header "Nama Barange"; accept the corrected form too.
_SHOPEE_AFFILIATE_PRODUCT_NAME = ("namabarange", "namabarang")
_SHOPEE_AFFILIATE_LINE_KEYS = ("idbarang", "idmodel", "idpromosi")
# Line status meaning the commission is confirmed by Shopee.
_SHOPEE_AFFILIATE_VALIDATED_STATUSES = {"selesai"}
_CENT = Decimal("0.01")


def _header_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value or "").strip().lower())


def _normalize_headers(headers: list[Any]) -> dict[str, int]:
    normalized_headers: dict[str, int] = {}
    for index, header in enumerate(headers):
        if header is None or not str(header).strip():
            continue
        key = _header_key(header)
        if key in normalized_headers:
            raise ShopeeReportError("Report contains duplicate or ambiguous column headers.")
        normalized_headers[key] = index
    return normalized_headers


def _shopee_affiliate_layout(
    normalized_headers: dict[str, int],
) -> tuple[dict[str, int], tuple[int | None, ...], tuple[int, ...]] | None:
    """Return (columns, line-key columns, Sub ID columns) for a native export."""
    if not _SHOPEE_AFFILIATE_SIGNATURE.issubset(normalized_headers):
        return None
    columns = {
        target: normalized_headers[key]
        for target, key in _SHOPEE_AFFILIATE_COLUMNS.items()
        if key in normalized_headers
    }
    for key in _SHOPEE_AFFILIATE_PRODUCT_NAME:
        if key in normalized_headers:
            columns["product_name"] = normalized_headers[key]
            break
    line_columns = tuple(normalized_headers.get(key) for key in _SHOPEE_AFFILIATE_LINE_KEYS)
    sub_id_columns = tuple(
        normalized_headers[key] for key in _SHOPEE_AFFILIATE_SUB_ID_KEYS if key in normalized_headers
    )
    return columns, line_columns, sub_id_columns


def _resolve_columns(
    headers: list[Any], mapping: dict[str, str] | None,
) -> dict[str, int]:
    normalized_headers = _normalize_headers(headers)

    resolved: dict[str, int] = {}
    if mapping is not None:
        unknown = set(mapping) - _ALL_FIELDS
        if unknown:
            raise ShopeeReportError("Column mapping contains unsupported target fields.")
        for target, source in mapping.items():
            source_key = _header_key(source)
            if source_key not in normalized_headers:
                raise ShopeeReportError(f"Mapped source column for {target} was not found.")
            resolved[target] = normalized_headers[source_key]
        if len(set(resolved.values())) != len(resolved):
            raise ShopeeReportError("Column mapping assigns one report column to multiple fields.")
    else:
        for target, aliases in _ALIASES.items():
            matching = aliases.intersection(normalized_headers)
            if len(matching) > 1:
                raise ShopeeReportError(f"Report has multiple possible columns for {target}.")
            if matching:
                resolved[target] = normalized_headers[next(iter(matching))]

    missing = _REQUIRED_FIELDS - resolved.keys()
    if missing:
        raise ShopeeReportError(
            "Report is missing required columns: " + ", ".join(sorted(missing))
        )
    return resolved


def _cell(row: tuple[Any, ...] | list[Any], column: int | None) -> Any:
    if column is None or column >= len(row):
        return None
    return row[column]


def _text(value: Any) -> str | None:
    if value is None:
        return None
    result = str(value).strip()
    return result or None


def _amount(value: Any, field: str, row_number: int, *, optional: bool = False) -> Decimal | None:
    if value is None or not str(value).strip():
        if optional:
            return None
        raise ShopeeReportError(f"Row {row_number}: {field} is required.")
    raw = re.sub(r"(?i)idr|rp", "", str(value).strip())
    raw = raw.replace(" ", "").replace("\u00a0", "")
    if "," in raw and "." in raw:
        decimal_separator = "," if raw.rfind(",") > raw.rfind(".") else "."
        thousands_separator = "." if decimal_separator == "," else ","
        raw = raw.replace(thousands_separator, "")
        if decimal_separator == ",":
            raw = raw.replace(",", ".")
    elif "," in raw:
        tail = raw.rsplit(",", 1)[1]
        raw = raw.replace(",", ".") if len(tail) in (1, 2) else raw.replace(",", "")
    elif "." in raw:
        parts = raw.split(".")
        if len(parts) > 1 and all(len(part) == 3 for part in parts[1:]):
            raw = "".join(parts)
    try:
        result = Decimal(raw)
    except InvalidOperation as exc:
        raise ShopeeReportError(f"Row {row_number}: {field} is not a valid amount.") from exc
    return _checked_amount(result, field, row_number)


def _shopee_affiliate_amount(value: Any, field: str, row_number: int) -> Decimal:
    """Parse a native-export amount: dot decimal, no thousands separator.

    Shopee reports fractions of a rupiah (up to five decimals); they are rounded
    half-up to the cent so the value fits numeric(14, 2).
    """
    raw = str(value).strip() if value is not None else ""
    if not raw:
        raise ShopeeReportError(f"Row {row_number}: {field} is required.")
    if not re.fullmatch(r"-?\d+(\.\d+)?", raw):
        raise ShopeeReportError(f"Row {row_number}: {field} is not a valid amount.")
    result = Decimal(raw).quantize(_CENT, rounding=ROUND_HALF_UP)
    return _checked_amount(result, field, row_number)


def _checked_amount(result: Decimal, field: str, row_number: int) -> Decimal:
    if not result.is_finite():
        raise ShopeeReportError(f"Row {row_number}: {field} must be finite.")
    if result < 0:
        raise ShopeeReportError(f"Row {row_number}: {field} cannot be negative.")
    if result >= Decimal("1000000000000") or result != result.quantize(Decimal("0.01")):
        raise ShopeeReportError(
            f"Row {row_number}: {field} does not fit the database numeric(14, 2) column."
        )
    return result


def _order_date(value: Any, row_number: int) -> date | None:
    if value is None or not str(value).strip():
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    raw = str(value).strip()
    for date_format in ("%Y-%m-%d", "%Y/%m/%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(raw[:10], date_format).date()
        except ValueError:
            continue
    raise ShopeeReportError(f"Row {row_number}: order_date has an unsupported date format.")


def _rows_from_csv(content: bytes) -> Iterable[tuple[Any, ...]]:
    try:
        text = content.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ShopeeReportError("CSV must be UTF-8 encoded.") from exc
    sample = text[:8192]
    try:
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t")
    except csv.Error:
        dialect = csv.excel
    return csv.reader(io.StringIO(text), dialect)


def _rows_from_xlsx(content: bytes) -> Iterable[tuple[Any, ...]]:
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise ShopeeReportError(
            "XLSX support requires the openpyxl dependency. Install project requirements first."
        ) from exc
    try:
        workbook = load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        worksheet = workbook[workbook.sheetnames[0]]
    except Exception as exc:
        raise ShopeeReportError("XLSX file could not be read.") from exc

    def rows() -> Iterable[tuple[Any, ...]]:
        try:
            yield from worksheet.iter_rows(values_only=True)
        except Exception as exc:
            raise ShopeeReportError("XLSX worksheet could not be read.") from exc
        finally:
            workbook.close()

    return rows()


def parse_commission_report(
    content: bytes,
    filename: str,
    *,
    column_mapping: dict[str, str] | None = None,
) -> list[CommissionReportRow]:
    """Parse a downloaded Shopee CSV/XLSX commission report into validated rows.

    ``column_mapping`` maps canonical target names to the exact report headers,
    for example ``{"order_ref": "Order ID"}``. No database writes are performed.
    """
    if not content:
        raise ShopeeReportError("Report file is empty.")
    if len(content) > MAX_REPORT_BYTES:
        raise ShopeeReportError("Report file exceeds the 20 MiB size limit.")
    extension = Path(filename).suffix.lower()
    if extension == ".csv":
        source_rows = iter(_rows_from_csv(content))
    elif extension == ".xlsx":
        source_rows = iter(_rows_from_xlsx(content))
    else:
        raise ShopeeReportError("Only CSV and XLSX reports are supported.")

    try:
        headers = list(next(source_rows))
    except StopIteration as exc:
        raise ShopeeReportError("Report has no header row.") from exc
    # An explicit mapping always wins; otherwise recognise the native export.
    layout = (
        _shopee_affiliate_layout(_normalize_headers(headers))
        if column_mapping is None else None
    )
    if layout is not None:
        columns, line_columns, sub_id_columns = layout
    else:
        columns, line_columns = _resolve_columns(headers, column_mapping), ()
        sub_id_columns = (columns["sub_ids"],) if "sub_ids" in columns else ()

    parsed: list[CommissionReportRow] = []
    seen_order_refs: set[str] = set()
    for row_number, source_row in enumerate(source_rows, start=2):
        row = tuple(source_row)
        if not any(_text(value) for value in row):
            continue
        order_ref = _text(_cell(row, columns.get("order_ref")))
        status = _text(_cell(row, columns.get("commission_status")))
        if not order_ref:
            raise ShopeeReportError(f"Row {row_number}: order_ref is required.")
        if line_columns:
            # One order can hold several lines (item, model, promotion), so the
            # idempotency key is the order ID plus the line identity.
            order_ref = "/".join(
                [order_ref] + [_text(_cell(row, column)) or "-" for column in line_columns]
            )
        if len(order_ref) > 150:
            raise ShopeeReportError(f"Row {row_number}: order_ref exceeds 150 characters.")
        if order_ref in seen_order_refs:
            raise ShopeeReportError(f"Row {row_number}: duplicate order_ref in this report.")
        seen_order_refs.add(order_ref)
        if not status:
            raise ShopeeReportError(f"Row {row_number}: commission_status is required.")
        if len(status) > 40:
            raise ShopeeReportError(f"Row {row_number}: commission_status exceeds 40 characters.")
        shop_product_id = _text(_cell(row, columns.get("shop_product_id")))
        if shop_product_id and len(shop_product_id) > 100:
            raise ShopeeReportError(f"Row {row_number}: shop_product_id exceeds 100 characters.")
        currency = (_text(_cell(row, columns.get("currency"))) or "IDR").upper()
        if len(currency) != 3:
            raise ShopeeReportError(f"Row {row_number}: currency must be a 3-letter code.")
        if layout is not None:
            estimated_commission = _shopee_affiliate_amount(
                _cell(row, columns.get("estimated_commission")),
                "estimated_commission", row_number,
            )
            # The export has no separate validated amount: a completed line is
            # Shopee's confirmation of the commission.
            validated_commission = (
                estimated_commission
                if status.strip().lower() in _SHOPEE_AFFILIATE_VALIDATED_STATUSES
                else None
            )
        else:
            estimated_commission = _amount(
                _cell(row, columns.get("estimated_commission")),
                "estimated_commission", row_number,
            )
            validated_commission = _amount(
                _cell(row, columns.get("validated_commission")),
                "validated_commission", row_number, optional=True,
            )
        assert estimated_commission is not None
        traffic_channel = _text(_cell(row, columns.get("traffic_channel")))
        if traffic_channel and len(traffic_channel) > 60:
            raise ShopeeReportError(f"Row {row_number}: traffic_channel exceeds 60 characters.")
        sub_ids = ",".join(
            value for value in (_text(_cell(row, column)) for column in sub_id_columns) if value
        ) or None
        if sub_ids and len(sub_ids) > 255:
            raise ShopeeReportError(f"Row {row_number}: Sub IDs exceed 255 characters.")
        parsed.append(
            CommissionReportRow(
                row_number=row_number,
                order_ref=order_ref,
                commission_status=status,
                estimated_commission=estimated_commission,
                validated_commission=validated_commission,
                product_name=_text(_cell(row, columns.get("product_name"))),
                shop_product_id=shop_product_id,
                order_date=_order_date(_cell(row, columns.get("order_date")), row_number),
                currency=currency,
                traffic_channel=traffic_channel,
                sub_ids=sub_ids,
            )
        )
    return parsed
