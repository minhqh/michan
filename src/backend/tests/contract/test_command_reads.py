"""Owner/Admin privacy and side-effect-free polling."""

from uuid import uuid4

from sqlalchemy import text

from tests.auth_support import bearer, login
from tests.contract.test_command_http import URL, body, validate


def test_nonowner_and_missing_are_same404_and_admin_can_read(
    dashboard, auth_client, db_engine
):
    admin = bearer(login(auth_client)["access_token"])
    home = bearer(login(auth_client, "Nh\u00e0")["access_token"])
    rejected = auth_client.post(URL, headers=admin, json=body()).json()
    forbidden = auth_client.get(URL + "/" + rejected["cmd_id"], headers=home)
    missing = auth_client.get(URL + "/" + str(uuid4()), headers=home)
    assert forbidden.status_code == missing.status_code == 404
    assert forbidden.json()["code"] == missing.json()["code"] == "COMMAND_NOT_FOUND"
    result = auth_client.get(URL + "/" + rejected["cmd_id"], headers=admin)
    assert result.status_code == 200
    validate(result.json(), "Command")
    with db_engine.connect() as connection:
        before = connection.execute(text("SELECT * FROM commands")).all()
    for _ in range(3):
        assert (
            auth_client.get(URL + "/" + rejected["cmd_id"], headers=admin).status_code
            == 200
        )
    with db_engine.connect() as connection:
        assert connection.execute(text("SELECT * FROM commands")).all() == before
    assert result.headers["cache-control"] == "no-store"
