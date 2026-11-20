import json
from copy import deepcopy

import pytest
from sqlalchemy import select, update

from michan_backend.common.db import DataIntegrityError, MutationGuard
from michan_backend.common.errors import Problem
from tests.dashboard_support import dashboard_state, manifest, service


@pytest.mark.parametrize("group", ["gateway", "devices", "sensors"])
@pytest.mark.parametrize(
    "name,valid_name",
    [
        pytest.param("bad" + chr(0xD800) + "name", False, id="lone-high-surrogate"),
        pytest.param("bad" + chr(0xDFFF) + "name", False, id="lone-low-surrogate"),
        pytest.param("Nhà 家 🏠", True, id="unicode-name"),
    ],
)
@pytest.mark.parametrize("version", ["1", "1.0", "2"])
def test_manifest_schema_runtime_and_cli_agree_on_unicode_and_version(
    accounts,
    database_settings,
    db_engine,
    tmp_path,
    capsys,
    group,
    name,
    valid_name,
    version,
):
    from jsonschema import Draft202012Validator

    from michan_backend.cli import main
    from michan_backend.dashboard.canonical import strict_json
    from michan_backend.dashboard.provisioning import validate
    from tests.dashboard_support import CONTRACTS

    value = manifest()
    target = value[group] if group == "gateway" else value[group][0]
    target["name"] = name
    raw = json.dumps(value, ensure_ascii=True).replace(
        '"schema_version": 1', '"schema_version": ' + version
    )
    source = tmp_path / "manifest.json"
    source.write_text(raw, encoding="utf-8")
    schema = json.loads((CONTRACTS / "dashboard-provisioning.schema.json").read_bytes())
    schema_valid = Draft202012Validator(schema).is_valid(json.loads(raw))
    accepted = valid_name and version in {"1", "1.0"}
    parsed = strict_json(raw)
    try:
        normalized = validate(parsed, "test-gateway")
    except ValueError:
        runtime_valid = False
    else:
        runtime_valid = True
        assert normalized["schema_version"] == 1
    before = dashboard_state(db_engine)
    with db_engine.connect() as connection:
        revision = connection.scalar(select(MutationGuard.revision))
    code = main(
        ["provision-dashboard", "--file", str(source)],
        settings=database_settings,
        engine=db_engine,
    )
    output = capsys.readouterr()
    if accepted:
        assert code == 0 and "CREATED" in output.out
        after = dashboard_state(db_engine)
        source.write_text(
            raw.replace('"schema_version": ' + version, '"schema_version": 1.0'),
            encoding="utf-8",
        )
        assert (
            main(
                ["provision-dashboard", "--file", str(source)],
                settings=database_settings,
                engine=db_engine,
            )
            == 0
        )
        assert "NO_CHANGE" in capsys.readouterr().out
        assert dashboard_state(db_engine) == after
    else:
        assert code == 2 and output.err.strip() == "VALIDATION_ERROR"
        assert dashboard_state(db_engine) == before
        with db_engine.connect() as connection:
            assert connection.scalar(select(MutationGuard.revision)) == revision
    assert runtime_valid == accepted
    assert schema_valid == accepted


def test_provision_noop_conflict(dashboard, db_engine):
    from michan_backend.dashboard.models import DashboardCatalog

    before = dashboard_state(db_engine)
    with db_engine.connect() as c:
        rev = c.scalar(select(MutationGuard.revision))
    value = manifest()
    value["sensors"].reverse()
    value["devices"].reverse()
    value["sensors"][-1]["quantities"].reverse()
    assert dashboard.provision(value) == "NO_CHANGE"
    assert dashboard_state(db_engine) == before
    with db_engine.connect() as c:
        assert c.scalar(select(MutationGuard.revision)) == rev
        assert len(c.scalar(select(DashboardCatalog.__table__.c.cursor_key))) == 32
    value["gateway"]["name"] += " changed"
    assert dashboard.provision(value) == "CATALOG_CONFLICT"
    assert dashboard_state(db_engine) == before


@pytest.mark.parametrize(
    "change",
    [
        lambda v: v.update(extra=1),
        lambda v: v.update(schema_version=True),
        lambda v: v["devices"].append(deepcopy(v["devices"][0])),
        lambda v: v["sensors"][0].update(sensor_id=" bad"),
        lambda v: v["sensors"][0].update(gateway_id="other"),
        lambda v: v["gateway"].update(gateway_id="other"),
        lambda v: v["sensors"][0]["quantities"].pop(),
        lambda v: v["sensors"][0]["quantities"][0].update(unit="raw"),
        lambda v: v["sensors"][0]["quantities"][0].update(minimum=1000),
        lambda v: v["sensors"][0]["quantities"][0].update(minimum=float("nan")),
        lambda v: v["sensors"][1]["quantities"][0].update(maximum=1024),
        lambda v: v["sensors"][0].update(type="FAN"),
    ],
)
def test_invalid_manifest_is_atomic(
    accounts, db_sessions, fake_clock, database_settings, db_engine, change
):
    svc = service(db_sessions, fake_clock, database_settings)
    before = dashboard_state(db_engine)
    value = manifest()
    change(value)
    with pytest.raises(ValueError):
        svc.provision(value)
    assert dashboard_state(db_engine) == before


def test_setup_corruption_and_empty(
    accounts, db_sessions, fake_clock, database_settings, db_engine
):
    from michan_backend.dashboard.models import DashboardCatalog

    svc = service(db_sessions, fake_clock, database_settings)
    with pytest.raises(Problem, match="SETUP_REQUIRED"):
        svc.trusted_gateways()
    value = manifest()
    value["devices"] = []
    value["sensors"] = []
    assert svc.provision(value) == "CREATED"
    assert svc.trusted_devices() == {"items": []}
    with db_engine.begin() as c:
        c.execute(update(DashboardCatalog.__table__).values(fingerprint="a" * 64))
    with pytest.raises(DataIntegrityError):
        svc.trusted_gateways(gateway_id="absent")


def test_bootstrap_required(db_sessions, fake_clock, database_settings):
    with pytest.raises(Problem, match="SETUP_REQUIRED"):
        service(db_sessions, fake_clock, database_settings).provision(manifest())


def test_provision_rolls_back(
    accounts, db_sessions, fake_clock, database_settings, db_engine, database_fault
):
    before = dashboard_state(db_engine)
    with (
        database_fault(
            lambda sql: sql.startswith("INSERT INTO sensor_quantity_current"),
            lambda: RuntimeError("injected"),
        ),
        pytest.raises(RuntimeError),
    ):
        service(db_sessions, fake_clock, database_settings).provision(manifest())
    assert dashboard_state(db_engine) == before


def test_cli(accounts, database_settings, db_engine, tmp_path, capsys):
    from michan_backend.cli import main

    p = tmp_path / "DashboardCatalog.__table__.json"
    p.write_text(json.dumps(manifest()), encoding="utf-8")
    args = ["provision-dashboard", "--file", str(p)]
    assert main(args, settings=database_settings, engine=db_engine) == 0
    assert "CREATED" in capsys.readouterr().out
    assert main(args, settings=database_settings, engine=db_engine) == 0
    assert "NO_CHANGE" in capsys.readouterr().out
    p.write_text('{"schema_version":1,"schema_version":1}')
    assert main(args, settings=database_settings, engine=db_engine) == 2


@pytest.mark.parametrize("read", ["gateways", "devices", "latest", "history"])
def test_corrupt_current_fails_before_empty_filter(
    dashboard, db_engine, fake_clock, read, accounts
):
    from michan_backend.dashboard import models
    from tests.dashboard_support import event

    dashboard.ingest(event(fake_clock))
    with db_engine.begin() as c:
        c.execute(
            update(models.SensorQuantityCurrent.__table__)
            .where(models.SensorQuantityCurrent.__table__.c.sensor_id == "dht-01")
            .values(error_gateway_id="test-gateway", error_event_id="event-1")
        )
    with pytest.raises(DataIntegrityError):
        if read == "history":
            dashboard.trusted_history(
                [("gateway_id", "absent")], subject=accounts["home"]
            )
        else:
            getattr(dashboard, "trusted_" + read)(gateway_id="absent")


def test_cli_setup_conflict_and_safe_failure(
    database_settings, db_engine, tmp_path, capsys, request
):
    from michan_backend.cli import main

    p = tmp_path / "manifest.json"
    p.write_text(json.dumps(manifest()), encoding="utf-8")
    args = ["provision-dashboard", "--file", str(p)]
    assert main(args, settings=database_settings, engine=db_engine) == 1
    assert "SETUP_REQUIRED" in capsys.readouterr().err
    request.getfixturevalue("accounts")
    assert main(args, settings=database_settings, engine=db_engine) == 0
    value = manifest()
    value["gateway"]["name"] = "changed"
    p.write_text(json.dumps(value), encoding="utf-8")
    assert main(args, settings=database_settings, engine=db_engine) == 1
    assert "CATALOG_CONFLICT" in capsys.readouterr().out
    assert (
        main(
            ["provision-dashboard", "--file", str(tmp_path / "missing")],
            settings=database_settings,
            engine=db_engine,
        )
        == 2
    )
