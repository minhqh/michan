import time

import pytest

from michan_backend.common.config import Settings
from michan_backend.voice.adapter import NLPAdapter, NLPUnavailable
from tests.fakes.nlp_http import nlp_server


def settings(**values):
    return Settings(
        _env_file=None,
        database_url="sqlite+pysqlite:///unused.db",
        gateway_id="test-gateway",
        cors_origins=["http://localhost:5173"],
        **values,
    )


def test_nlp_http_contract():
    with nlp_server({"intent": "GET_ENV_STATUS", "confidence": 0.6}) as (url, calls):
        assert NLPAdapter(settings(nlp_url=url)).recognize("môi trường") == (
            "GET_ENV_STATUS",
            0.6,
        )
        assert calls == [{"text": "môi trường"}]


@pytest.mark.parametrize(
    "response,status",
    [
        ({"intent": "OTHER", "confidence": 0.9}, 200),
        ({"intent": "TURN_ON_FAN", "confidence": True}, 200),
        ({"intent": "TURN_ON_FAN", "confidence": 10**400}, 200),
        ({"detail": "unavailable"}, 503),
    ],
)
def test_nlp_invalid_or_error_is_unavailable(response, status):
    with nlp_server(response, status=status) as (url, _), pytest.raises(NLPUnavailable):
        NLPAdapter(settings(nlp_url=url)).recognize("bật quạt")


def test_nlp_absolute_timeout():
    with nlp_server(delay=1) as (url, _):
        start = time.monotonic()
        with pytest.raises(NLPUnavailable):
            NLPAdapter(settings(nlp_url=url, nlp_timeout_seconds=0.2)).recognize(
                "bật quạt"
            )
        assert time.monotonic() - start < 0.8
