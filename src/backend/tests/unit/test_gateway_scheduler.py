import asyncio
import threading

import pytest


def test_bounded_queue_reserves_result_credit_before_work():
    from michan_backend.gateway.scheduler import Mailbox
    box = Mailbox()
    for number in range(64):
        assert box.admit("telemetry", number)
    assert not box.admit("telemetry", 65)
    assert box.credits == 64
    for number in range(64):
        assert box.pop() == ("telemetry", number)
        # Popping work does not free outbound result credit.
        assert not box.admit("telemetry", 65)
    for _ in range(64):
        box.release()
    assert box.credits == 0
    assert box.admit("telemetry", 99)


def test_control_fairness_and_receipt_capacity():
    from michan_backend.gateway.scheduler import Mailbox
    box = Mailbox()
    assert box.admit("telemetry", "data")
    for number in range(16):
        assert box.admit("receipt", number)
    assert not box.admit("receipt", 17)
    assert [box.pop()[0] for _ in range(5)] == ["receipt"] * 4 + ["telemetry"]


def test_single_worker_off_loop_and_cancel_drains_active_operation():
    from michan_backend.gateway.scheduler import Worker
    async def run():
        worker = Worker("test-data")
        entered, release = threading.Event(), threading.Event()
        main_thread = threading.get_ident()
        def job():
            assert threading.get_ident() != main_thread
            entered.set()
            assert release.wait(5)
            return "committed"
        task = asyncio.create_task(worker.run(job))
        while not entered.is_set():
            if task.done():
                await task
            await asyncio.sleep(0.001)
        task.cancel()
        await asyncio.sleep(0)
        assert worker.busy
        release.set()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert not worker.busy
        assert await worker.run(lambda: 42) == 42
        await worker.close()
    asyncio.run(run())


def test_writer_serializes_send_and_close_and_cancels_before_close():
    from michan_backend.gateway.scheduler import SocketWriter
    async def run():
        active = 0
        sequence = []
        class Socket:
            async def send_text(self, text):
                nonlocal active
                active += 1
                assert active == 1
                try:
                    if text == "stall":
                        await asyncio.Event().wait()
                    else:
                        await asyncio.sleep(0)
                        sequence.append(text)
                finally:
                    active -= 1
            async def close(self, code, reason):
                assert active == 0
                sequence.append(code)
        writer = SocketWriter(timeout=0.02)
        socket = Socket()
        await asyncio.gather(writer.send(socket, "one"), writer.send(socket, "two"))
        with pytest.raises(TimeoutError):
            await writer.send(socket, "stall")
        await writer.close(socket, 1013, "BACKPRESSURE")
        assert sequence == ["one", "two", 1013]
    asyncio.run(run())


def test_prepare_failure_returns_reserved_credit_and_removes_work():
    from michan_backend.gateway.scheduler import JobScheduler
    async def run():
        scheduler = JobScheduler()
        def broken():
            raise ValueError("invalid preparation")
        with pytest.raises(ValueError):
            scheduler.submit_prepared("telemetry", broken, lambda result: None)
        assert scheduler.mailbox.credits == 0
        assert scheduler.mailbox.pop() is None
        await scheduler.close()
    asyncio.run(run())


def test_outbound_limit_counts_utf8_bytes_before_socket_call():
    from michan_backend.gateway.scheduler import SocketWriter
    async def run():
        sent = []
        class Socket:
            async def send_text(self, text):
                sent.append(text)
        writer = SocketWriter()
        exact = "🌡" * 4096
        await writer.send(Socket(), exact)
        with pytest.raises(ValueError, match="contract limit"):
            await writer.send(Socket(), exact + " ")
        assert sent == [exact]
        assert writer.active == 0
    asyncio.run(run())


def test_read_worker_prioritizes_auth_and_bounds_pending_slots():
    from michan_backend.gateway.scheduler import JobScheduler
    async def run():
        scheduler = JobScheduler()
        order = []
        settings = asyncio.create_task(scheduler.read_job("settings", lambda: order.append("settings")))
        auth = asyncio.create_task(scheduler.read_job("auth", lambda: order.append("auth")))
        await asyncio.sleep(0)
        for kind in ("settings", "auth"):
            with pytest.raises(RuntimeError, match="slot unavailable"):
                await scheduler.read_job(kind, lambda: pytest.fail("unbounded submission"))
        scheduler.start()
        try:
            await asyncio.wait_for(asyncio.gather(settings, auth), 5)
            assert order == ["auth", "settings"]
        finally:
            await scheduler.close()
    asyncio.run(run())


def test_real_adapter_session_created_used_closed_on_same_worker(dashboard, database_settings, fake_clock):
    from sqlalchemy.orm import Session, sessionmaker

    from michan_backend.gateway.adapter import GatewayAdapter
    from michan_backend.gateway.scheduler import Worker

    calls = []
    class TracedSession(Session):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            calls.append((id(self), "create", threading.get_ident()))

        def execute(self, *args, **kwargs):
            calls.append((id(self), "execute", threading.get_ident()))
            return super().execute(*args, **kwargs)

        def close(self):
            calls.append((id(self), "close", threading.get_ident()))
            return super().close()

    dashboard.sessions = sessionmaker(bind=dashboard.sessions.kw["bind"], class_=TracedSession)
    adapter = GatewayAdapter(database_settings, fake_clock)
    adapter.dashboard = dashboard
    loop_thread = threading.get_ident()
    async def run():
        worker = Worker("audit-session")
        try:
            await worker.run(adapter.authenticate)
            await worker.run(adapter.latest_settings)
        finally:
            await worker.close()
    asyncio.run(run())
    assert sum(kind == "create" for _, kind, _ in calls) == 2
    assert sum(kind == "close" for _, kind, _ in calls) == 2
    assert any(kind == "execute" for _, kind, _ in calls)
    assert len({thread for _, _, thread in calls}) == 1
    assert calls[0][2] != loop_thread
