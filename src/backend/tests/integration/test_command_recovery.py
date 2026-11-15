"""No execution replay, durable UNKNOWN and bounded read-only reconciliation."""

import time
from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from tests.contract.test_command_http import URL, body
from tests.fakes.command_peer import CommandPeer
from tests.integration.test_command_nominal import wait_sync
from tests.integration.test_gateway_backpressure import entered


def status(host, headers, cmd_id):
    response = host.http.get(URL + "/" + cmd_id, headers=headers)
    assert response.status_code == 200
    return response.json()
