"""Environment settings and fixed session and rate limits."""
from ipaddress import ip_network
from typing import ClassVar
from urllib.parse import urlsplit

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class Settings(BaseSettings):
    """Validated deployment settings and fixed single-worker security limits."""
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        hide_input_in_errors=True,
        frozen=True,
    )

    database_url: SecretStr = Field(repr=False)
    gateway_id: str = Field(min_length=1, max_length=64)
    cors_origins: tuple[str, ...]
    session_ttl_seconds: int = 3600
    forwarded_allow_ips: str = ""
    web_concurrency: int = 1
    uvicorn_workers: int = 1
    db_busy_timeout_ms: int = Field(default=5000, gt=0)
    db_tx_max_attempts: int = Field(default=3, ge=1)
    log_level: str = "INFO"
    bootstrap_admin_username: str | None = Field(default=None, repr=False)
    bootstrap_admin_password: SecretStr | None = Field(default=None, repr=False)
    gateway_credential: SecretStr | None = Field(default=None, repr=False)

    nlp_url: str | None = None
    nlp_timeout_seconds: float = Field(default=2.0, gt=0, le=2, allow_inf_nan=False)
    recommend_url: str | None = None
    recommend_timeout_seconds: float = Field(default=5.0, gt=0, le=30, allow_inf_nan=False)
    ai_credential: SecretStr | None = Field(default=None, repr=False)

    @field_validator("nlp_url", "recommend_url")
    @classmethod
    def valid_nlp_url(cls, value: str | None) -> str | None:
        """Allow optional HTTP AI endpoints without embedded secrets or fragments."""
        if not value:
            return None

        parsed=urlsplit(value)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.fragment
        ):
            raise ValueError("AI URL must be an HTTP endpoint without credentials")

        _ = parsed.port

        return value

    SPAM_WINDOW_SECONDS: ClassVar[int] = 60
    GLOBAL_IP_LIMIT: ClassVar[int] = 300
    LOGIN_IP_LIMIT: ClassVar[int] = 10
    READ_USER_LIMIT: ClassVar[int] = 120
    WRITE_USER_LIMIT: ClassVar[int] = 20

    @field_validator("database_url")
    @classmethod
    def supported_database(cls, value: SecretStr) -> SecretStr:
        """Restrict persistence URLs to the supported SQLite and PostgreSQL drivers."""
        try:
            url = make_url(value.get_secret_value())
            if url.drivername == "sqlite+pysqlite":
                valid = (
                    bool(url.database)
                    and url.database != ":memory:"
                    and not url.host and not url.query
                )
            else:
                valid = (
                    url.drivername == "postgresql+psycopg"
                    and bool(url.database) and bool(url.host)
                )

            if not valid:
                raise ValueError
        except (ArgumentError, ValueError):
            raise ValueError("Use a SQLite file or PostgreSQL psycopg database URL") from None

        return value

    @field_validator("gateway_id")
    @classmethod
    def gateway_not_blank(cls, value: str) -> str:
        """Reject a Gateway identifier consisting only of whitespace."""
        if value != value.strip() or not value:
            raise ValueError("GATEWAY_ID must be nonblank without surrounding whitespace")

        return value

    @field_validator("cors_origins")
    @classmethod
    def exact_origins(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        """Require explicit frontend origins without wildcard matching."""
        for value in values:
            try:
                url = urlsplit(value)
                valid = (url.scheme in {"http", "https"} and url.hostname and
                    not url.username and not url.password and not url.path and
                    not url.query and not url.fragment and "*" not in value)
                _ = url.port  # Access validates the port range.
            except ValueError:
                valid = False

            if not valid:
                raise ValueError("CORS_ORIGINS must contain exact HTTP(S) origins")

        return values

    @field_validator("session_ttl_seconds", mode="before")
    @classmethod
    def fixed_ttl(cls, value: object) -> int:
        """Keep session lifetime aligned with the published authentication policy."""
        if type(value) is int and value == 3600 or type(value) is str and value == "3600":
            return 3600

        raise ValueError("SESSION_TTL_SECONDS must be 3600 seconds")

    @field_validator("web_concurrency", "uvicorn_workers", mode="before")
    @classmethod
    def single_worker(cls, value: object) -> int:
        """Reject multiple workers because connection authority is process-local."""
        if type(value) is int and value == 1 or type(value) is str and value == "1":
            return 1

        raise ValueError("Only one worker is supported")

    @field_validator("forwarded_allow_ips")
    @classmethod
    def explicit_proxy_allowlist(cls, value: str) -> str:
        """Accept only explicit trusted proxy addresses or networks."""
        if not value:
            return value

        try:
            for entry in value.split(","):
                network = ip_network(entry.strip(), strict=False)
                if network.prefixlen == 0:
                    raise ValueError
        except ValueError:
            raise ValueError("FORWARDED_ALLOW_IPS requires explicit IPs/networks, no wildcard") from None

        return ",".join(entry.strip() for entry in value.split(","))

    @field_validator("log_level")
    @classmethod
    def supported_log_level(cls, value: str) -> str:
        """Normalize and validate the configured application logging level."""
        if value not in {"CRITICAL", "ERROR", "WARNING", "INFO", "DEBUG"}:
            raise ValueError("Invalid LOG_LEVEL")

        return value
