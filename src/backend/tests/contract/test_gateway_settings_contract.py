"""DRAFT-MOCK settings snapshots, receipts and authenticated Gateway connection callbacks."""
import json
from decimal import Decimal

import pytest
from pydantic import ValidationError

pytestmark = pytest.mark.gateway_mock


def test_latest_projection_has_only_gateway_contract_fields(auth_app):
    snapshot = auth_app.state.settings_service.read_latest_gateway_snapshot("test-gateway")
    wire = snapshot.model_dump(mode="json")
    assert wire == {
        "type": "settings.snapshot", "schema_version": 1, "gateway_id": "test-gateway",
        "config_version": 1, "settings": {"automation_mode": "Suggest", "temperature_threshold": 32},
    }
    assert isinstance(wire["settings"]["temperature_threshold"], (int, float))
    with pytest.raises(ValidationError):
        snapshot.config_version = 2
    with pytest.raises(ValidationError):
        snapshot.settings.automation_mode = "Auto"


def receipt_payload():
    return {"type": "settings.applied", "schema_version": 1, "gateway_id": "test-gateway", "config_version": 1}


@pytest.mark.parametrize("field,value", [
    ("type", "command.ack"), ("schema_version", True), ("schema_version", 1.0),
    ("schema_version", "1"), ("schema_version", 2), ("config_version", True),
    ("config_version", 1.0), ("config_version", 0), ("config_version", "1"),
    ("gateway_id", ""), ("gateway_id", "g" * 65), ("gateway_id", None),
    ("cmd_id", "not-a-command"), ("device_id", "not-a-device"),
])
def test_receipt_rejects_invalid_closed_wire_schema(field, value):
    from michan_backend.system_settings.gateway_port import GatewayReceipt
    payload = receipt_payload()
    payload[field] = value
    with pytest.raises(ValidationError):
        GatewayReceipt.model_validate(payload)


@pytest.mark.parametrize("missing", list(receipt_payload()))
def test_receipt_requires_every_field(missing):
    from michan_backend.system_settings.gateway_port import GatewayReceipt
    payload = receipt_payload()
    del payload[missing]
    with pytest.raises(ValidationError):
        GatewayReceipt.model_validate(payload)


@pytest.mark.parametrize("value", [True, "32.1", None, Decimal("32.15"), Decimal("1e-10000"),
                                 Decimal("50.00000000000000001"), 32.1])
def test_snapshot_validates_exact_projection_without_float_input(value):
    from michan_backend.system_settings.gateway_port import GatewayProjection
    with pytest.raises(ValidationError):
        GatewayProjection(automation_mode="Auto", temperature_threshold=value)


def test_snapshot_json_number_round_trip_and_closed_schema():
    from michan_backend.system_settings.gateway_port import GatewaySnapshot
    payload = {"type": "settings.snapshot", "schema_version": 1, "gateway_id": "test-gateway",
                   "config_version": 7, "settings": {"automation_mode": "Auto", "temperature_threshold": Decimal("33.50")}}
    snapshot = GatewaySnapshot.model_validate(payload)
    wire = json.loads(snapshot.model_dump_json(), parse_float=Decimal)
    assert wire["settings"]["temperature_threshold"] == Decimal("33.5")
    assert type(wire["settings"]["temperature_threshold"]) is Decimal
    payload["settings"]["away_mode"] = True
    with pytest.raises(ValidationError):
        GatewaySnapshot.model_validate(payload)


@pytest.mark.parametrize("field,value", [
    ("schema_version", True), ("schema_version", 1.0), ("schema_version", "1"),
    ("schema_version", 2), ("config_version", False), ("config_version", 1.0),
    ("config_version", 0), ("gateway_id", ""), ("gateway_id", "g" * 65),
    ("gateway_id", None), ("type", "command"), ("settings", None), ("token", "secret"),
])
def test_snapshot_rejects_invalid_envelope(field, value):
    from michan_backend.system_settings.gateway_port import GatewaySnapshot
    payload = {"type": "settings.snapshot", "schema_version": 1, "gateway_id": "test-gateway",
                   "config_version": 1, "settings": {"automation_mode": "Suggest", "temperature_threshold": 32}}
    payload[field] = value
    with pytest.raises(ValidationError):
        GatewaySnapshot.model_validate(payload)


def test_default_app_rejects_connection_callbacks_without_adapter(auth_app, db_engine):
    from michan_backend.system_settings.gateway_port import (
        GatewayConnectionContext,
        InvalidGatewayConnection,
    )
    from tests.auth_support import business_snapshot
    service = auth_app.state.settings_service
    context = GatewayConnectionContext("test-gateway", "self-declared")
    before = business_snapshot(db_engine)
    with pytest.raises(InvalidGatewayConnection):
        service.gateway_connection_ready(context)
    with pytest.raises(InvalidGatewayConnection):
        service.read_latest_gateway_snapshot("wrong")
    assert service.record_gateway_receipt(context, receipt_payload()) == "invalid"
    assert business_snapshot(db_engine) == before
