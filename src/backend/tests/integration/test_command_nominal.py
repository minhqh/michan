"""US1-AS1/2/5: real HTTP→WS→original ACK, test peer has no durable claim."""

import time
from datetime import datetime, timedelta

import pytest
from sqlalchemy import text

from tests.contract.test_command_http import URL, body, validate
from tests.fakes.command_peer import CommandPeer

pytestmark = pytest.mark.gateway_transport


def wait_sync(db_engine):
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        with db_engine.connect() as connection:
            if (
                connection.scalar(
                    text(
                        "SELECT COUNT(*) FROM device_controls WHERE bound_ledger_id IS NOT NULL"
                    )
                )
                == 3
                and connection.scalar(
                    text("SELECT COUNT(*) FROM led_alert_observations")
                )
                == 1
            ):
                return
        time.sleep(0.01)
    pytest.fail("Current control sync and fresh LED fixture did not commit")
