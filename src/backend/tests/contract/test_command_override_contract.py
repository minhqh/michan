"""Current sync, trusted clock and priority are execution prerequisites."""

import pytest

from tests.contract.test_command_http import URL, body
from tests.fakes.command_peer import CommandPeer
from tests.integration.test_command_nominal import wait_sync
