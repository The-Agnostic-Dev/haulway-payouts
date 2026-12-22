from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    port: int = 5129
    log_level: str = "INFO"
    database_url: str = "postgresql://haulway:haulway@localhost:5432/haulway_payouts"
    database_pool_size: int = 10
    public_url: str = "http://localhost:5129"

    # haulway-api
    api_url: str = "http://localhost:5127"
    api_timeout_seconds: float = 10.0
    api_page_size: int = 500
    service_token: str = "dev-service-token"
    payouts_signing_secret: str = "dev-payouts-secret"

    # Which bank provider takes which currency
    provider_ngn: str = "kudabridge"
    provider_ghs: str = "stanline"
    provider_kes: str = "stanline"
    provider_ngn_fallback: str = "stanline"
    provider_timeout_seconds: float = 15.0

    kudabridge_url: str = "http://localhost:5129/_dev/kudabridge"
    kudabridge_key: str = "kb_test_key"
    kudabridge_webhook_secret: str = "kb_test_webhook"
    stanline_url: str = "http://localhost:5129/_dev/stanline"
    stanline_client: str = "haulway-test"
    stanline_secret: str = "sl_test_secret"

    # Rules
    max_attempts: int = 3
    first_check_after_seconds: int = 60
    give_up_checking_after_hours: int = 48
    review_above_ngn_minor: int = 500_000_000
    review_above_ghs_minor: int = 4_000_000
    review_above_kes_minor: int = 45_000_000

    # Worker
    worker_poll_seconds: float = 1.0
    send_batch_size: int = 25
    outbox_batch_size: int = 50
    inline_worker: bool = False
    scheduler_enabled: bool = True
    cutoff_hour: int = 6

    # Local development
    dev_tools: bool = True
    dev_bank_delay_seconds: float = 2.0
    report_email: str = "finance@haulway.test"

    def provider_for(self, currency: str) -> str:
        return {
            "NGN": self.provider_ngn,
            "GHS": self.provider_ghs,
            "KES": self.provider_kes,
        }[currency]

    def fallback_for(self, currency: str) -> str | None:
        return self.provider_ngn_fallback or None if currency == "NGN" else None

    def review_above(self, currency: str) -> int:
        return {
            "NGN": self.review_above_ngn_minor,
            "GHS": self.review_above_ghs_minor,
            "KES": self.review_above_kes_minor,
        }[currency]


@lru_cache
def settings() -> Settings:
    return Settings()
