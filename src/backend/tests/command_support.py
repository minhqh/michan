"""004 draft fixtures, using existing isolated database/clock/authority seams."""

from datetime import timedelta
from uuid import uuid4

import pytest


@pytest.fixture
def command_context(fake_clock):
    now = fake_clock.utcnow()
    return {
        "process_id": str(uuid4()),
        "connection_id": str(uuid4()),
        "ledger_id": str(uuid4()),
        "sync_id": str(uuid4()),
        "clock_status": "TRUSTED",
        "sync_sent_at": now,
        "led_alert": {
            "state": "INACTIVE",
            "reasons": [],
            "source_revision": 1,
            "report_sequence": 1,
            "observed_at": now,
            "valid_until": now + timedelta(seconds=8),
        },
    }
