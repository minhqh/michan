"""US2 account-scoped permanent identities, including durable refusals."""

from sqlalchemy import text

from tests.auth_support import bearer, login
from tests.contract.test_command_http import URL, body
