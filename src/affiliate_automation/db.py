from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.orm import sessionmaker

from src.affiliate_automation.config import Settings, settings
from src.affiliate_automation.models import Base


class DatabaseConfigurationError(ValueError):
    """Raised when required PostgreSQL settings are not configured."""


def validate_database_settings(config: Settings = settings) -> None:
    missing = [
        name
        for name, value in (
            ("DB_USER", config.db_user),
            ("DB_PASSWORD", config.db_password.get_secret_value()),
            ("DB_NAME", config.db_name),
        )
        if not value.strip()
    ]
    if missing:
        raise DatabaseConfigurationError(
            "PostgreSQL configuration is missing: " + ", ".join(missing)
        )


def make_database_url(config: Settings = settings) -> URL:
    return URL.create(
        drivername="postgresql+psycopg",
        username=config.db_user,
        password=config.db_password.get_secret_value(),
        host=config.db_host,
        port=config.db_port,
        database=config.db_name,
    )


database_url = make_database_url()
engine = create_engine(
    database_url,
    pool_pre_ping=True,
    pool_size=5,
    max_overflow=10,
)

SessionLocal = sessionmaker(
    bind=engine,
    autoflush=False,
    autocommit=False,
)


def test_connection() -> int:
    validate_database_settings()
    with engine.connect() as connection:
        return connection.execute(text("SELECT 1")).scalar_one()


def init_db() -> None:
    validate_database_settings()
    Base.metadata.create_all(bind=engine)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
