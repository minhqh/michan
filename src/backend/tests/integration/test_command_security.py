"""US1-AS3/6: admission order, revalidation and shared budgets."""

import pytest
from sqlalchemy import text

from tests.auth_support import bearer, login
from tests.contract.test_command_http import URL, body
