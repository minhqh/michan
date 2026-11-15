"""US1-AS4/6: unavailable state persists denial; infrastructure failures do not."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from tests.auth_support import bearer, login
from tests.contract.test_command_http import URL, body
from tests.fakes.command_peer import CommandPeer
from tests.integration.test_command_nominal import wait_sync
from tests.integration.test_gateway_authentication import frames
