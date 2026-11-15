import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import insert, select, update

from michan_backend.common.db import MutationGuard
from michan_backend.identity.models import User
from michan_backend.system_settings.models import GatewaySyncState, SystemSettings
from tests.auth_support import PASSWORD, business_snapshot, login
from tests.contract.test_users_api import create

pytestmark = pytest.mark.database


def bootstrap(app, username="First", password=PASSWORD):
    return app.state.identity.bootstrap_admin(username, password)


def test_bootstrap_defaults_once_and_login_create_account(app_factory, db_engine, fake_clock):
    app = app_factory()
    assert bootstrap(app) is True
    with db_engine.connect() as conn:
        admin = conn.execute(select(User.__table__)).mappings().one()
        settings = conn.execute(select(SystemSettings.__table__)).mappings().one()
        sync = conn.execute(select(GatewaySyncState.__table__)).mappings().one()
        assert admin["role"] == "ADMIN" and admin["password_hash"].startswith("$argon2id$")
        assert (settings["automation_mode"], settings["temperature_threshold_tenths"],
                settings["away_mode"], settings["confirm_override_enabled"],
                settings["max_sensor_age_seconds"], settings["suggestion_ttl_seconds"]) == ("Suggest",320,False,True,30,60)
        assert settings["settings_version"] == sync["desired_gateway_version"] == 1
        assert settings["updated_by"] == admin["user_id"] and settings["updated_at"] == fake_clock.utcnow()
        assert sync["acknowledged_gateway_version"] is None and sync["last_ack_at"] is None
        assert conn.execute(select(MutationGuard.initialized_at)).scalar_one() == fake_clock.utcnow()
    with db_engine.begin() as conn:
        conn.execute(update(SystemSettings).values(away_mode=True))
    before = business_snapshot(db_engine)
    assert bootstrap(app, "Different", "different-password") is False
    assert business_snapshot(db_engine) == before
    with TestClient(app) as client:
        token = login(client, "First")["access_token"]
        assert create(client, token, "Next").status_code == 201


def test_bootstrap_failure_rolls_back_every_table(app_factory, db_engine, database_fault):
    app = app_factory()
    before = business_snapshot(db_engine)
    with (
        database_fault(
            lambda sql: sql.startswith("INSERT INTO gateway_sync_state"),
            lambda: RuntimeError("injected failure"),
        ),
        pytest.raises(RuntimeError),
    ):
        bootstrap(app)
    assert business_snapshot(db_engine) == before
    assert bootstrap(app) is True


@pytest.mark.parametrize("damage", ["partial", "missing_settings", "missing_sync", "missing_admin"])
def test_bootstrap_rejects_partial_or_damaged_state_without_repair(app_factory, db_engine, damage):
    app = app_factory()
    if damage == "partial":
        with db_engine.begin() as conn:
            conn.execute(insert(User), {"user_id": "partial", "username": "partial", "username_normalized": "partial",
                "password_hash": "fixture", "role": "ADMIN", "created_at": app.state.clock.utcnow()})
    else:
        bootstrap(app)
        with db_engine.begin() as conn:
            if damage == "missing_settings":
                conn.execute(GatewaySyncState.__table__.delete())
                conn.execute(SystemSettings.__table__.delete())
            elif damage == "missing_sync":
                conn.execute(GatewaySyncState.__table__.delete())
            else:
                conn.execute(update(User).values(role="HOME_USER"))
    before = business_snapshot(db_engine)
    from michan_backend.common.db import DataIntegrityError
    with pytest.raises(DataIntegrityError):
        bootstrap(app)
    assert business_snapshot(db_engine) == before


def test_cli_hidden_prompt_and_safe_output(app_factory, database_settings, db_engine, monkeypatch, capsys):
    from michan_backend import cli
    prompts = []
    monkeypatch.setattr("builtins.input", lambda prompt: "First")
    def hidden(prompt):
        prompts.append(prompt)
        return PASSWORD
    monkeypatch.setattr(cli.getpass, "getpass", hidden)
    assert cli.main(["bootstrap-admin"], settings=database_settings, engine=db_engine) == 0
    output = capsys.readouterr()
    assert prompts and PASSWORD not in output.out + output.err
    assert "created" in output.out.lower()
    with TestClient(app_factory()) as client:
        assert login(client, "First")["user"]["role"] == "ADMIN"


def test_two_cli_invocations_share_guard(database_settings, db_engine, barrier_factory):
    from michan_backend import cli
    barrier = barrier_factory(2)
    def run(index):
        settings = database_settings.model_copy(update={
            "bootstrap_admin_username": f"First-{index}", "bootstrap_admin_password": SecretStr(PASSWORD)})
        barrier.wait()
        return cli.main(["bootstrap-admin"], settings=settings, engine=db_engine)
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(run, range(2))) == [0,0]
    with db_engine.connect() as conn:
        assert len(conn.execute(select(User)).all()) == 1
        assert conn.execute(select(MutationGuard.revision)).scalar_one() == 1


def test_two_cli_processes_initialize_only_once(database_settings, db_engine):
    # Both child processes use the selected test engine and the same isolated schema.
    import re

    from tests.conftest import BACKEND
    env = dict(os.environ, DATABASE_URL=database_settings.database_url.get_secret_value(),
               GATEWAY_ID=database_settings.gateway_id, CORS_ORIGINS="[]",
               BOOTSTRAP_ADMIN_PASSWORD=PASSWORD)
    if db_engine.dialect.name == "postgresql":
        with db_engine.connect() as conn:
            schema = conn.exec_driver_sql("SELECT current_schema()").scalar_one()
        assert re.fullmatch("michan_test_[0-9a-f]{32}", schema)
        env["PGOPTIONS"] = f"-c search_path={schema}"
    barrier = Barrier(2, timeout=15)
    def run(index):
        barrier.wait()
        return subprocess.run([sys.executable, "-m", "michan_backend.cli", "bootstrap-admin"],
                              cwd=BACKEND, env={**env, "BOOTSTRAP_ADMIN_USERNAME": f"first-{index}"},
                              check=False, capture_output=True, text=True, timeout=40,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(run, range(2)))
    assert [result.returncode for result in results] == [0,0]
    output = "".join(result.stdout + result.stderr for result in results)
    assert PASSWORD not in output
    assert output.count("Admin created.") == 1 and output.count("Already initialized.") == 1
    with db_engine.connect() as conn:
        assert len(conn.execute(select(User)).all()) == 1


def test_cli_refuses_echo_fallback_and_password_argv(database_settings, db_engine, monkeypatch, capsys):
    import warnings

    from michan_backend import cli
    monkeypatch.setattr("builtins.input", lambda prompt: "First")
    def no_terminal(prompt):
        warnings.warn("Cannot control echo.", cli.getpass.GetPassWarning)
        pytest.fail("must not read stdin after echo warning")
    monkeypatch.setattr(cli.getpass, "getpass", no_terminal)
    before = business_snapshot(db_engine)
    assert cli.main(["bootstrap-admin"], settings=database_settings, engine=db_engine) == 1
    assert business_snapshot(db_engine) == before
    assert cli.main(["bootstrap-admin", "--password", "sentinel-secret"]) == 2
    output = capsys.readouterr()
    assert "sentinel-secret" not in output.out + output.err


def test_bootstrap_rejects_gateway_mismatch_without_reset(app_factory, db_engine):
    app = app_factory()
    bootstrap(app)
    with db_engine.begin() as conn:
        conn.execute(update(GatewaySyncState).values(gateway_id="different"))
    before = business_snapshot(db_engine)
    from michan_backend.common.errors import Problem
    with pytest.raises(Problem) as error:
        bootstrap(app)
    assert error.value.code == "CONFIGURATION_ERROR"
    assert business_snapshot(db_engine) == before


@pytest.mark.parametrize("field,value", [("temperature_threshold_tenths", 320.5), ("max_sensor_age_seconds", 30.5)])
def test_bootstrap_rejects_fractional_persisted_integer(app_factory, db_engine, field, value):
    if db_engine.dialect.name != "sqlite":
        pytest.skip("SQLite dynamic typing corruption case; PostgreSQL enforces integer storage")
    from sqlalchemy import text

    from michan_backend.common.db import DataIntegrityError
    app = app_factory()
    bootstrap(app)
    with db_engine.begin() as conn:
        conn.execute(text(f"UPDATE system_settings SET {field}=:value"), {"value": value})
    before = business_snapshot(db_engine)
    with pytest.raises(DataIntegrityError):
        bootstrap(app)
    assert business_snapshot(db_engine) == before
