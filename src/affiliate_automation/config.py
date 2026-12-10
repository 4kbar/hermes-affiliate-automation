import re

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_env: str = "development"
    app_host: str = "127.0.0.1"
    app_port: int = Field(default=8000, ge=1, le=65535)

    meta_api_version: str = "v27.0"
    meta_ad_account_id: str = ""
    meta_access_token: SecretStr = SecretStr("")
    enable_meta_write: bool = False

    db_user: str = ""
    db_password: SecretStr = SecretStr("")
    db_host: str = "127.0.0.1"
    db_port: int = Field(default=5432, ge=1, le=65535)
    db_name: str = ""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    @field_validator("meta_api_version")
    @classmethod
    def validate_meta_api_version(cls, value: str) -> str:
        if not re.fullmatch(r"v\d+\.\d+", value.strip()):
            raise ValueError("META_API_VERSION must look like vNN.N")
        return value.strip()

    @field_validator("enable_meta_write")
    @classmethod
    def keep_meta_write_disabled(cls, value: bool) -> bool:
        if value:
            raise ValueError("Meta write operations are disabled in this release")
        return False


settings = Settings()
