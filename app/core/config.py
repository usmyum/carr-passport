from decimal import Decimal

from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    app_name: str = "Car Passport"
    app_env: str = "local"

    database_url: str

    # Separate database so running the suite never touches dev data.
    test_database_url: str | None = None

    # Auth
    jwt_secret_key: str
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 30
    refresh_token_expire_days: int = 30

    # bcrypt cost: each +1 doubles the time to hash (and to guess). 12 is
    # about 0.25s. Tests drop it to 4 (the minimum); never do that in prod.
    bcrypt_rounds: int = Field(default=12, ge=4, le=31)

    # Redis: shared rate-limit counters and the background-job queue.
    # Without it rate limits are per-process and the worker can't run.
    redis_url: str | None = None

    # Object storage (MinIO locally, S3-compatible in production)
    s3_endpoint_url: str | None = None

    # Only needed locally, where the API reaches MinIO over the Docker
    # network (`minio:9000`) but a presigned URL has to be reachable from a
    # browser on the host (`localhost:9000`) instead. In production there's
    # one real public S3 endpoint, so this is left unset and falls back to
    # `s3_endpoint_url`.
    s3_public_endpoint_url: str | None = None

    s3_bucket: str = "car-passport"
    s3_access_key: str = ""
    s3_secret_key: str = ""
    s3_region: str = "us-east-1"

    # Uploads
    max_upload_size_mb: int = 10

    # Email (Mailpit locally — see http://localhost:8025 — any SMTP provider
    # in production: SES, SendGrid, Resend, Postmark all speak SMTP)
    smtp_host: str = "localhost"
    smtp_port: int = 1025
    smtp_username: str = ""
    smtp_password: str = ""
    smtp_use_tls: bool = False
    email_from: str = "Car Passport <no-reply@carpassport.local>"

    # Where links in emails point (the web/mobile app that will call the
    # API's /auth/verify-email and /auth/reset-password).
    frontend_url: str = "http://localhost:3000"

    # One-time links
    email_verification_expire_hours: int = 24
    password_reset_expire_minutes: int = 60

    # AI (receipt scanning). Without a key the scan endpoint answers 503 and
    # everything else works as before.
    anthropic_api_key: str = ""
    ai_model: str = "claude-sonnet-5-5"

    # Plans: AI actions (receipt scans today; every AI feature draws on the
    # same allowance) per calendar month, UTC. FREE_SCANS_PER_MONTH is the
    # old name, still read.
    free_ai_actions_per_month: int = Field(
        default=5,
        validation_alias=AliasChoices(
            "free_ai_actions_per_month",
            "free_scans_per_month",
        ),
    )

    # Fair-use cap for Pro. Unset = unlimited. Worth setting before launch,
    # so one account can't run up an unbounded AI bill.
    pro_ai_actions_per_month: int | None = None

    # Optional: model prices in USD per million tokens, from Anthropic's
    # pricing page. Only used to show costs in `scripts/ai_usage_report.py`;
    # tokens are recorded either way.
    ai_price_input_per_mtok: Decimal | None = None
    ai_price_output_per_mtok: Decimal | None = None

    # Billing (Stripe). Without a secret key the billing endpoints answer
    # 503. Prices are created in the Stripe dashboard, so changing what Pro
    # costs never needs a deploy — only these ids live here.
    stripe_secret_key: str = ""
    stripe_webhook_secret: str = ""
    stripe_price_monthly: str = ""
    stripe_price_yearly: str = ""

    # Have Stripe calculate and collect sales tax / VAT. Needs Stripe Tax
    # set up in the dashboard first.
    stripe_automatic_tax: bool = False

    @model_validator(mode="after")
    def _refuse_weak_secrets_outside_local(self) -> "Settings":
        """Anywhere but a laptop, a guessable JWT secret means anyone can
        sign tokens as any user. Better not to start at all."""

        if self.app_env != "local" and (
            self.jwt_secret_key == "change-me-in-production"
            or len(self.jwt_secret_key) < 32
        ):
            raise ValueError(
                "JWT_SECRET_KEY is the example value or shorter than 32 "
                "characters. Generate one with: openssl rand -hex 32"
            )

        return self

    @property
    def max_upload_size_bytes(self) -> int:
        return self.max_upload_size_mb * 1024 * 1024

    @property
    def is_local(self) -> bool:
        return self.app_env == "local"

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )


settings = Settings()
