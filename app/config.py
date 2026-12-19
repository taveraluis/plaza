from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    secret_key: str
    database_url: str
    public_base_url: str = "http://localhost:8181"
    umami_website_id: str = ""
    cookie_secure: bool = False
    timezone: str = "America/Tijuana"
    access_token_minutes: int = 60 * 24 * 7
    marketplace_name: str = "Plaza"
    vapid_public_key: str = ""
    vapid_private_key: str = ""
    vapid_subject: str = "mailto:admin@example.com"

    seed_demo: bool = False
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""

    @property
    def stripe_enabled(self) -> bool:
        return bool(self.stripe_secret_key and self.stripe_webhook_secret)


@lru_cache
def get_settings() -> Settings:
    return Settings()
