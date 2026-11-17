"""T007 baseline: inherited003 authority protects the shared database commit."""

from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from sqlalchemy import text

from michan_backend.common.db import write_transaction
from michan_backend.gateway.session import GatewayState
from michan_backend.system_settings.gateway_port import InvalidGatewayConnection


def test_evidence_adapter_rechecks_authority_before_queued_work(
    database_settings, fake_clock
):
    import asyncio

    from michan_backend.gateway.adapter import GatewayAdapter
    from michan_backend.gateway.scheduler import JobScheduler

    async def run():
        adapter = GatewayAdapter(database_settings, fake_clock)
        adapter.scheduler = JobScheduler()
        old, _ = adapter.state.replace(lambda c: None)
        results, calls = [], []
        done = asyncio.Event()

        class Consumer:
            def accept_evidence(self, context, attempt):
                calls.append(attempt)
                return "committed"

        adapter.commands = Consumer()
        submit = getattr(adapter, "submit_command_evidence", lambda *args: False)

        def complete(result):
            results.append(result)
            adapter.scheduler.mailbox.release()
            done.set()

        assert submit(old, "original ACK", complete), (
            "Evidence must use bounded Gateway worker seam"
        )
        adapter.state.replace(lambda c: None)
        adapter.scheduler.start()
        try:
            await asyncio.wait_for(done.wait(), 3)
            assert not calls
            assert isinstance(results[0], InvalidGatewayConnection)
            assert adapter.scheduler.mailbox.credits == 0
        finally:
            await adapter.scheduler.close()

    asyncio.run(run())


def test_current_authority_precedes_database_guard_and_holds_through_commit(
    db_sessions, db_engine, fake_clock
):
    state = GatewayState("test-gateway", fake_clock)
    old, _ = state.replace(lambda c: None)
    entered, release, replaced = Event(), Event(), Event()

    def operation(session):
        entered.set()
        assert release.wait(5)
        session.execute(text("UPDATE mutation_guard SET revision=23 WHERE guard_id=1"))

    def admitted():
        with state.business(old):
            write_transaction(db_sessions, operation)

    def replace():
        value = state.replace(lambda c: None)
        replaced.set()
        return value

    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(admitted)
        assert entered.wait(5)
        second = pool.submit(replace)
        try:
            assert not replaced.wait(0.05)
        finally:
            release.set()
        first.result(5)
        second.result(5)
    with pytest.raises(InvalidGatewayConnection), state.business(old):
        write_transaction(
            db_sessions, lambda s: pytest.fail("stale context reached database")
        )
    with db_engine.connect() as connection:
        assert (
            connection.execute(text("SELECT revision FROM mutation_guard")).scalar_one()
            == 23
        )
