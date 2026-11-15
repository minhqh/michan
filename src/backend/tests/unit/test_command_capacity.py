"""TC-C03/C10: evidence has its own bounded lane, sharing the original64 credits."""

from michan_backend.gateway.scheduler import Mailbox


def test_repeated_scheduler_start_does_not_overlap_worker_loops():
    import asyncio

    import pytest

    from michan_backend.gateway.scheduler import JobScheduler

    async def run():
        scheduler = JobScheduler()
        scheduler.start()
        original = tuple(scheduler.tasks)
        try:
            scheduler.start()
            assert tuple(scheduler.tasks) == original, (
                "Repeated startup must not create another data/read loop"
            )
        finally:
            await scheduler.close()
            for task in original:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*original, return_exceptions=True)
        with pytest.raises(RuntimeError, match="closed"):
            scheduler.start()

    asyncio.run(run())


def test_scheduler_reclaims_untransferred_reservations_on_shutdown():
    import asyncio

    from michan_backend.gateway.scheduler import JobScheduler

    async def run():
        scheduler = JobScheduler()
        reserve = getattr(scheduler, "reserve", lambda kind: None)
        credit = reserve("evidence")
        assert credit is not None, (
            "Scheduler must own cleanup of outstanding reservations"
        )
        await scheduler.close()
        assert scheduler.mailbox.credits == 0
        credit.release()
        assert scheduler.mailbox.credits == 0
        assert reserve("evidence") is None

    asyncio.run(run())


def test_scheduler_reserved_work_wakes_single_data_worker():
    import asyncio

    from michan_backend.gateway.scheduler import JobScheduler

    async def run():
        scheduler = JobScheduler()
        reserve = getattr(scheduler, "reserve", lambda kind: None)
        credit = reserve("evidence")
        assert credit is not None, (
            "Reserved work must be transferable to the existing data worker"
        )
        scheduler.start()
        done = asyncio.Event()
        results = []

        def completed(value):
            results.append(value)
            scheduler.mailbox.release()
            done.set()

        try:
            credit.enqueue((lambda: 42, completed))
            await asyncio.wait_for(done.wait(), 3)
            assert results == [42] and scheduler.mailbox.credits == 0
        finally:
            credit.release()
            await scheduler.close()

    asyncio.run(run())


def test_result_credit_reservation_without_enqueuing_work():
    box = Mailbox()
    reserve = getattr(box, "reserve", lambda kind: None)
    credit = reserve("evidence")
    assert credit is not None, (
        "Admission must reserve bounded result capacity before transaction"
    )
    assert box.credits == 1 and box.pop() is None
    credit.release()
    credit.release()
    assert box.credits == 0


def test_reservations_share_capacity_with_queued_work_and_rollback():
    box = Mailbox()
    reserve = getattr(box, "reserve", lambda kind: None)
    credits = [reserve("evidence") for _ in range(16)]
    assert all(credits), "Evidence reservations must be real bounded ownership tokens"
    assert reserve("evidence") is None
    for i in range(48):
        assert box.admit("telemetry", i)
    assert box.credits == 64
    assert not box.admit("receipt", "overflow")
    credits[0].release()
    assert reserve("evidence") is not None


def test_reservation_transfer_and_discard_release_exactly_once():
    box = Mailbox()
    reserve = getattr(box, "reserve", lambda kind: None)
    credit = reserve("evidence")
    assert credit is not None, "Transaction must transfer its reservation after commit"
    credit.enqueue("work")
    assert box.credits == 1
    credit.release()  # no longer caller-owned
    assert box.credits == 1
    box.discard_queued()
    assert box.credits == 0


def test_evidence_lane_is_distinct_from_settings_receipts():
    box = Mailbox()
    for i in range(16):
        assert box.admit("receipt", ("settings", i))
    for i in range(16):
        assert box.admit("evidence", ("command", i)), (
            "settings must not consume evidence queue capacity"
        )
    assert not box.admit("evidence", 17)
    assert box.credits == 32


def test_evidence_retains_kind_and_rotates_without_starving_telemetry():
    box = Mailbox()
    for i in range(4):
        assert box.admit("receipt", i)
        assert box.admit("evidence", i)
    assert box.admit("telemetry", "sensor")
    kinds = [box.pop()[0] for _ in range(5)]
    assert kinds[:4] == ["receipt", "evidence", "receipt", "evidence"]
    assert kinds[4] == "telemetry"


def test_evidence_total_is_sixty_four_and_discard_releases_once():
    box = Mailbox()
    for i in range(48):
        assert box.admit("telemetry", i)
    for i in range(16):
        assert box.admit("evidence", i)
    assert not box.admit("receipt", "overflow")
    box.pop()
    box.discard_queued()
    assert box.credits == 1
    box.release()
    assert box.credits == 0
