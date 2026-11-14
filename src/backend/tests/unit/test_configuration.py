from datetime import UTC, datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from michan_backend.common.clock import SystemClock, utc_rfc3339
from michan_backend.common.config import Settings
from tests.fakes.clock import FakeClock


def config(**overrides):
    return Settings(_env_file=None, **{
        "database_url": "sqlite+pysqlite:///test.db",
        "gateway_id": "gateway-01",
        "cors_origins": ["http://localhost:5173"],
        **overrides,
    })


@pytest.mark.parametrize("url", ["sqlite+pysqlite:///a.db", "postgresql+psycopg://u:placeholder@localhost/test_db"])
def test_supported_database_urls(url):
    assert config(database_url=url).database_url.get_secret_value() == url


@pytest.mark.parametrize("overrides", [
    {"database_url": "sqlite+pysqlite:///:memory:"},
    {"database_url": "mysql://localhost/db"},
    {"database_url": "sqlite+pysqlite:///test.db?mode=memory"},
    {"gateway_id": ""}, {"gateway_id": " "}, {"gateway_id": "x" * 65},
    {"cors_origins": ["*"]}, {"cors_origins": ["https://a.test/path"]},
    {"cors_origins": ["https://user:secret@a.test"]},
    {"session_ttl_seconds": 3601}, {"session_ttl_seconds": 3600.0},
    {"session_ttl_seconds": True}, {"db_busy_timeout_ms": 0},
    {"db_tx_max_attempts": 0}, {"web_concurrency": 2}, {"uvicorn_workers": 2},
    {"forwarded_allow_ips": "*"}, {"forwarded_allow_ips": "0.0.0.0/0"},
    {"forwarded_allow_ips": "127.0.0.1,*"}, {"log_level": "BODY_DUMP"},
])
def test_invalid_configuration(overrides):
    with pytest.raises(ValidationError):
        config(**overrides)


def test_required_environment_and_secret_redaction(monkeypatch):
    for name in ("DATABASE_URL", "GATEWAY_ID", "CORS_ORIGINS"):
        monkeypatch.delenv(name, raising=False)
    with pytest.raises(ValidationError) as error:
        Settings(_env_file=None)
    assert {item["loc"][0] for item in error.value.errors()} >= {"database_url", "gateway_id", "cors_origins"}
    value = config(database_url="postgresql+psycopg://u:sentinel-secret@localhost/test_db",
                   bootstrap_admin_password="sentinel-password")
    assert "sentinel" not in repr(value)
    assert "sentinel" not in value.model_dump_json()
    with pytest.raises(ValidationError) as error:
        config(database_url="bad://sentinel-secret")
    assert "sentinel" not in str(error.value)


def test_environment_policy_and_proxy(monkeypatch):
    monkeypatch.setenv("SESSION_TTL_SECONDS", "3600")
    monkeypatch.setenv("CORS_ORIGINS", '["https://example.test"]')
    monkeypatch.setenv("DATABASE_URL", "sqlite+pysqlite:///local.db")
    monkeypatch.setenv("GATEWAY_ID", "one")
    monkeypatch.setenv("FORWARDED_ALLOW_IPS", "127.0.0.1, 10.0.0.0/24,::1")
    monkeypatch.setenv("LOGIN_LIMIT_REQUESTS", "999")
    value = Settings(_env_file=None)
    assert value.session_ttl_seconds == 3600
    assert value.cors_origins == ("https://example.test",)
    assert value.forwarded_allow_ips == "127.0.0.1,10.0.0.0/24,::1"
    assert (value.SPAM_WINDOW_SECONDS, value.GLOBAL_IP_LIMIT, value.LOGIN_IP_LIMIT,
            value.READ_USER_LIMIT, value.WRITE_USER_LIMIT) == (60, 300, 10, 120, 20)
    assert value.web_concurrency == value.uvicorn_workers == 1
    assert value.db_busy_timeout_ms == 5000
    assert value.db_tx_max_attempts == 3


def test_clocks_have_independent_axes_and_utc_wire_format():
    clock = FakeClock()
    initial = clock.utcnow()
    clock.advance(wall_seconds=3600)
    assert clock.utcnow() == initial + timedelta(seconds=3600)
    assert clock.monotonic_ns() == 0
    clock.advance(monotonic_ns=60_000_000_000)
    assert clock.utcnow() == initial + timedelta(seconds=3600)
    assert clock.monotonic_ns() == 60_000_000_000
    assert utc_rfc3339(datetime(2026, 1, 1, 7, tzinfo=timezone(timedelta(hours=7)))) == "2026-01-01T00:00:00Z"
    with pytest.raises(ValueError):
        utc_rfc3339(datetime(2026, 1, 1))  # noqa: DTZ001 - Exercise rejection of a naive datetime.
    real = SystemClock()
    assert real.utcnow().tzinfo == UTC
    assert real.monotonic_ns() <= real.monotonic_ns()
