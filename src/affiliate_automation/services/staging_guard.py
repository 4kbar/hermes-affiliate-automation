"""Shared write guard for services that persist operator data."""

from sqlalchemy.orm import Session

STAGING_DATABASE = "hermes_affiliate_staging"


def require_staging_or_sqlite(session: Session, error_type: type[Exception]) -> str:
    """Return the dialect name, refusing PostgreSQL databases other than staging.

    SQLite is allowed so services can be unit tested; any other dialect is
    refused. Raise ``error_type`` so each service keeps its own error contract.
    """
    bind = session.get_bind()
    dialect = bind.dialect.name
    if dialect == "postgresql":
        if bind.url.database != STAGING_DATABASE:
            raise error_type(f"Writes are restricted to {STAGING_DATABASE}.")
        return dialect
    if dialect == "sqlite":
        return dialect
    raise error_type("Writes require PostgreSQL staging or SQLite.")
