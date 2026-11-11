import json
from decimal import Decimal

import pytest

from tests.auth_support import bearer, login, business_snapshot
from tests.settings_support import PATH, patch

BAD_NUMBERS = ["50.00000000000000001", "49.999999999999999999999999999999",
               "32.100000000000000000000000000001", "1e-10000", "-1e-10000",
               "1e10000", "-0.1", "50.1", "32.15"]
GOOD_NUMBERS = ["0", "50", "32.10", "3.21e1", "50.000000000000000000000000000000", "0e-10000"]


@pytest.mark.parametrize("number", BAD_NUMBERS)
def test_raw_json_numbers_rejected_without_rounding(auth_client, db_engine, number):
    token = login(auth_client)["access_token"]
    before = business_snapshot(db_engine)
    body = ('{"expected_version":1,"away_mode":true,"temperature_threshold":' + number + '}').encode()
    response = auth_client.patch(PATH, content=body, headers={**bearer(token), "Content-Type": "application/json"})
    assert response.status_code == 422 and response.json()["code"] == "VALIDATION_ERROR"
    assert business_snapshot(db_engine) == before


@pytest.mark.parametrize("number", GOOD_NUMBERS)
def test_exact_raw_json_numbers_accepted_and_returned_as_number(auth_client, number):
    token = login(auth_client)["access_token"]
    body = ('{"expected_version":1,"temperature_threshold":' + number + '}').encode()
    response = auth_client.patch(PATH, content=body, headers={**bearer(token), "Content-Type": "application/json"})
    assert response.status_code == 200
    value = json.loads(response.text, parse_float=Decimal)["temperature_threshold"]
    assert not isinstance(value, str) and value == Decimal(number)


@pytest.mark.parametrize("name,value", [
    ("automation_mode","auto"), ("automation_mode",1),
    ("away_mode",1), ("away_mode","true"), ("away_mode",None),
    ("confirm_override_enabled",0), ("confirm_override_enabled","false"),
    ("temperature_threshold",True), ("temperature_threshold","32"), ("temperature_threshold",None),
    ("max_sensor_age_seconds",0), ("max_sensor_age_seconds",3601), ("max_sensor_age_seconds",1.5),
    ("max_sensor_age_seconds",True), ("max_sensor_age_seconds","30"), ("max_sensor_age_seconds",None),
    ("suggestion_ttl_seconds",0), ("suggestion_ttl_seconds",3601), ("suggestion_ttl_seconds",30.0),
    ("suggestion_ttl_seconds",False), ("suggestion_ttl_seconds","60"), ("suggestion_ttl_seconds",None),
])
def test_strict_types_and_ranges_atomic(auth_client, db_engine, name, value):
    token = login(auth_client)["access_token"]
    before = business_snapshot(db_engine)
    response = patch(auth_client, token, expected_version=1, **{"automation_mode": "Auto", name: value})
    assert response.status_code == 422
    assert business_snapshot(db_engine) == before


@pytest.mark.parametrize("body", [
    b'{}', b'{"expected_version":1}', b'{"away_mode":true}',
    b'{"expected_version":null,"away_mode":true}', b'{"expected_version":true,"away_mode":true}',
    b'{"expected_version":1.0,"away_mode":true}', b'{"expected_version":1e0,"away_mode":true}',
    b'{"expected_version":1,"max_sensor_age_seconds":3e1}',
    b'{"expected_version":1,"max_sensor_age_seconds":30.0}',
    b'{"expected_version":1,"updated_by":"fake","away_mode":true}',
    b'{"expected_version":1,"unknown":42}', b'[]', b'null',
])
def test_closed_patch_and_strict_version(auth_client, db_engine, body):
    token = login(auth_client)["access_token"]
    before = business_snapshot(db_engine)
    response = auth_client.patch(PATH, content=body, headers={**bearer(token), "Content-Type":"application/json"})
    assert response.status_code == 422
    assert business_snapshot(db_engine) == before


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity"])
def test_non_json_numbers_rejected_by_decoder(auth_client, db_engine, number):
    token = login(auth_client)["access_token"]
    before = business_snapshot(db_engine)
    response = auth_client.patch(PATH, content=('{"expected_version":1,"temperature_threshold":'+number+'}').encode(),
                                 headers={**bearer(token), "Content-Type":"application/json"})
    assert response.status_code == 400 and response.json()["code"] == "INVALID_JSON"
    assert business_snapshot(db_engine) == before


@pytest.mark.parametrize("field", ["max_sensor_age_seconds", "suggestion_ttl_seconds"])
@pytest.mark.parametrize("value", [1,3600])
def test_duration_boundaries(auth_client, field, value):
    token = login(auth_client)["access_token"]
    response = patch(auth_client, token, expected_version=1, **{field:value})
    assert response.status_code == 200 and response.json()[field] == value
