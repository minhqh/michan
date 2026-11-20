import json

import pytest

from tests.contract.test_gateway_telemetry import event, result
from tests.dashboard_support import dashboard_state
from tests.gateway_transport_support import wait_ready_observation_persisted
from tests.integration.test_gateway_authentication import frames

pytestmark = pytest.mark.gateway_transport


@pytest.mark.parametrize("stage", ["sensor_events", "sensor_event_quantities", "sensor_quantity_current", "telemetry_diagnostics", "commit"])
def test_real_wire_sql_failure_rolls_back_event_and_retries(gateway_host, db_engine, stage):
    host = gateway_host
    with host.connect() as socket:
        frames(socket)
        wait_ready_observation_persisted(host, db_engine)
        payload = event(measurements={"temperature": 25})
        before = dashboard_state(db_engine)
        host.command("fault", target="sql", mode="error", code=stage)
        try:
            socket.send(json.dumps(payload))
            error = json.loads(socket.recv(timeout=10))
            assert error["type"] == "protocol.error" and error["code"] == "INTERNAL_ERROR"
            assert host.command("barrier", target="sql")["entered"]
            after = dashboard_state(db_engine)
            for table in before:
                assert after[table] == before[table], table
        finally:
            host.command("fault", target="sql", mode="clear")
        socket.send(json.dumps(dict(payload, is_replay=True)))
        assert result(socket)["disposition"] == "ACCEPTED"
        socket.send(json.dumps(dict(payload, is_replay=True)))
        assert result(socket)["disposition"] == "DUPLICATE"
