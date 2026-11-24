from datetime import timedelta

import pytest

from michan_backend.common.errors import Problem
from tests.dashboard_support import event


@pytest.mark.parametrize("page_size", [1, 100, 1000])
@pytest.mark.parametrize("order", ["asc", "desc"])
def test_frozen_history_with_new_live_replay_and_ties(
    dashboard, fake_clock, accounts, page_size, order
):
    now = fake_clock.utcnow()
    ids = ["A", "a", "é", "猫"]
    for uid in ids:
        assert (
            dashboard.ingest(
                event(
                    fake_clock,
                    uid,
                    measured_at=(now - timedelta(seconds=1)).isoformat(),
                    measurements={},
                )
            )["disposition"]
            == "ACCEPTED"
        )
    query = [("page_size", str(page_size)), ("order", order)]
    page = dashboard.trusted_history(query, subject=accounts["home"])
    found = [x["event_id"] for x in page["items"]]
    first = page["next_continuation"]
    for uid, replay in [("0", False), ("z", True)]:
        dashboard.ingest(
            event(
                fake_clock,
                uid,
                measured_at=(now - timedelta(seconds=1)).isoformat(),
                is_replay=replay,
            )
        )
    while page["next_continuation"]:
        cursor = page["next_continuation"]
        page = dashboard.trusted_history([("continuation", cursor)], subject=accounts["home"])
        assert (
            dashboard.trusted_history([("continuation", cursor)], subject=accounts["home"])
            == page
        )
        found += [x["event_id"] for x in page["items"]]
    assert found == (ids if order == "asc" else ids[::-1])
    assert page["query"]["order"] == order
    assert [
        x["event_id"] for x in dashboard.trusted_history([], subject=accounts["home"])["items"]
    ] == ["0", "A", "a", "z", "é", "猫"]
    if first:
        with pytest.raises(Problem):
            dashboard.trusted_history([("continuation", first)], subject=accounts["admin"])


def test_event_not_quantity_paging_and_empty(dashboard, fake_clock, accounts):
    for i in range(3):
        dashboard.ingest(
            event(
                fake_clock,
                str(i),
                measured_at=(fake_clock.utcnow() - timedelta(seconds=1)).isoformat(),
                measurements={"temperature": 25},
            )
        )
    page = dashboard.trusted_history([("page_size", "1")], subject=accounts["home"])
    assert len(page["items"]) == 1
    assert set(page["items"][0]["quantities"]) == {
        "temperature",
        "humidity",
        "light",
        "door_open",
    }
    assert page["items"][0]["quantities"]["humidity"]["value"] is None
    empty = dashboard.trusted_history([("sensor_id", "absent")], subject=accounts["home"])
    assert empty["items"] == [] and empty["next_continuation"] is None


@pytest.mark.parametrize("order", ["asc", "desc"])
def test_uncommitted_writer_not_in_fence(dashboard, fake_clock, accounts, db_engine, order):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    from sqlalchemy import event as sa_event

    now = fake_clock.utcnow() - timedelta(seconds=1)
    for uid in ("a", "c"):
        dashboard.ingest(event(fake_clock, uid, measured_at=now.isoformat()))
    inserted, release = Event(), Event()

    def pause(conn, cursor, sql, parameters, context, many):
        if sql.startswith("INSERT INTO sensor_events"):
            inserted.set()
            assert release.wait(10)

    sa_event.listen(db_engine, "after_cursor_execute", pause)
    try:
        with ThreadPoolExecutor(max_workers=1) as pool:
            future = pool.submit(
                dashboard.ingest,
                event(fake_clock, "b", measured_at=now.isoformat(), is_replay=True),
            )
            assert inserted.wait(10)
            try:
                page = dashboard.trusted_history(
                    [("page_size", "1"), ("order", order)], subject=accounts["home"]
                )
            finally:
                release.set()
            assert future.result(timeout=10)["disposition"] == "ACCEPTED"
    finally:
        release.set()
        sa_event.remove(db_engine, "after_cursor_execute", pause)
    next_page = dashboard.trusted_history(
        [("continuation", page["next_continuation"])], subject=accounts["home"]
    )
    assert [r["event_id"] for r in next_page["items"]] == (["c"] if order == "asc" else ["a"])
    assert [
        r["event_id"] for r in dashboard.trusted_history([], subject=accounts["home"])["items"]
    ] == ["a", "b", "c"]


def test_signed_cursor_requires_membership(dashboard, fake_clock, accounts, db_engine):
    from sqlalchemy import select

    from michan_backend.common.db import MutationGuard
    from michan_backend.dashboard import models
    from michan_backend.dashboard.continuation import decode, encode

    for uid in ("a", "b"):
        dashboard.ingest(
            event(
                fake_clock,
                uid,
                measured_at=(fake_clock.utcnow() - timedelta(seconds=1)).isoformat(),
            )
        )
    page = dashboard.trusted_history([("page_size", "1")], subject=accounts["home"])
    with db_engine.connect() as c:
        metadata = c.execute(select(models.DashboardCatalog.__table__)).mappings().one()
        revision = c.scalar(select(MutationGuard.revision))
    payload = decode(
        page["next_continuation"],
        metadata["cursor_key"],
        accounts["home"],
        metadata["catalog_id"],
        revision,
    )
    payload["last"]["event_id"] = "absent"
    forged = encode(payload, metadata["cursor_key"])
    with pytest.raises(Problem, match="VALIDATION_ERROR"):
        dashboard.trusted_history([("continuation", forged)], subject=accounts["home"])


def test_full_size_pages_count_events(dashboard, fake_clock, accounts):
    when = (fake_clock.utcnow() - timedelta(seconds=1)).isoformat()
    expected = [f"page-{i:04}" for i in range(1001)]
    for uid in expected:
        assert (
            dashboard.ingest(
                event(
                    fake_clock,
                    uid,
                    measured_at=when,
                    is_replay=True,
                    measurements={"temperature": 25},
                )
            )["disposition"]
            == "ACCEPTED"
        )
    for size in (100, 1000):
        query = [("page_size", str(size))]
        found = []
        while True:
            page = dashboard.trusted_history(query, subject=accounts["home"])
            assert len(page["items"]) <= size
            found.extend(v["event_id"] for v in page["items"])
            if page["next_continuation"] is None:
                break
            query = [("continuation", page["next_continuation"])]
        assert found == expected
