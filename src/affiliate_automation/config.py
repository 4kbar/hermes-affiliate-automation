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

    # Ads control policy (Phase 5). Defaults match the Rp50.000/day pilot.
    ads_max_campaign_daily_budget: int = Field(default=50000, ge=1)
    ads_max_account_daily_budget: int = Field(default=50000, ge=1)
    ads_min_daily_budget: int = Field(default=10000, ge=1)
    ads_max_budget_increase_pct: int = Field(default=20, ge=0, le=100)
    ads_approval_ttl_hours: int = Field(default=24, ge=1, le=168)
    ads_kill_switch_path: str = "control/kill_switch.json"
    # Shopee Sub ID prefix that marks an affiliate link used in Meta ads.
    # Commissions whose Sub ID starts with it count as ad revenue.
    ads_sub_id_prefix: str = Field(default="meta", min_length=1, max_length=50)
    # Local, git-ignored definition of the Phase 7 live pilot.
    pilot_file_path: str = "control/pilot.json"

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
