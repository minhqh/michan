"""Explicit mock adapter wiring, with production HTTP/auth/limiter/database."""
import pytest


@pytest.fixture
def gateway_adapter(auth_app, fake_clock):
    from tests.fakes.gateway import FakeGateway, FakeGatewayAdapter
    adapter = FakeGatewayAdapter("test-gateway", FakeGateway(), fake_clock)
    adapter.bind(auth_app.state.settings_service)
    auth_app.state.settings_service.gateway_port = adapter
    return adapter
