"""Bounded transport scheduling primitives."""
import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from fastapi import WebSocket

from michan_backend.commands.ports import Reservation


class Mailbox:
    """Bounded work queues whose shared credits survive until results are consumed."""
    def __init__(self) -> None:
        """Initialize empty work classes, reservation counts and shared result credits."""
        self.telemetry, self.receipts, self.evidence = deque(), deque(), deque()
        self.last_control_kind = "evidence"
        self.reserved = {"telemetry": 0, "receipt": 0, "evidence": 0}
        self.credits = 0
        self.control_run = 0
        self.high_water = 0

    def admit(self, kind: str, value: Any) -> bool:
        """Queue work only when both its class limit and shared result budget allow it."""
        target = self.queue(kind)
        capacity = 64 if kind == "telemetry" else 16
        if len(target) + self.reserved[kind] >= capacity or self.credits >= 64:
            return False

        self.credits += 1
        target.append(value)
        self.high_water = max(self.high_water, self.credits)

        return True

    def reserve(self, kind: str) -> Reservation[Any] | None:
        """Reserve loop-owned work/result capacity before transaction acceptance."""
        from michan_backend.commands.ports import Reservation
        queue = self.queue(kind)
        limit = 64 if kind == "telemetry" else 16
        if len(queue) + self.reserved[kind] >= limit or self.credits >= 64:
            return None

        self.reserved[kind] += 1
        self.credits += 1
        self.high_water = max(self.high_water, self.credits)

        def transfer(value: Any) -> None:
            """Move a reserved item into its queue without allocating another credit."""
            self.reserved[kind] -= 1
            queue.append(value)

        def release() -> None:
            """Return the reserved class slot and shared result credit."""
            self.reserved[kind] -= 1
            self.release()

        return Reservation(transfer, release)

    def queue(self, kind: str) -> deque[Any]:
        """Select the telemetry, receipt or evidence queue for a known work class."""
        return {
            "telemetry": self.telemetry,
            "receipt": self.receipts,
            "evidence": self.evidence
        }[kind]

    def pop(self) -> tuple[str, Any] | None:
        """Choose work fairly, limiting consecutive control jobs when telemetry is waiting."""
        if (self.receipts or self.evidence) and (self.control_run < 4 or not self.telemetry):
            self.control_run += 1
            kind = "evidence" if self.last_control_kind == "receipt" else "receipt"
            if not self.queue(kind):
                kind = "receipt" if kind == "evidence" else "evidence"

            self.last_control_kind = kind

            return kind, self.queue(kind).popleft()

        if self.telemetry:
            self.control_run = 0
            return "telemetry", self.telemetry.popleft()

        return None

    def release(self) -> None:
        """Return one consumed result credit and reject double release."""
        if self.credits <= 0:
            raise RuntimeError("Result credit released twice")

        self.credits -= 1

    def discard_queued(self) -> None:
        """Drop waiting work while retaining credits owned by active/results work."""
        self.credits -= len(self.telemetry) + len(self.receipts) + len(self.evidence)
        self.telemetry.clear()
        self.receipts.clear()
        self.evidence.clear()


class Worker:
    """A single-thread executor with one active job and no hidden submission backlog."""
    def __init__(self, name: str) -> None:
        """Create one named executor and an initially vacant submission slot."""
        self.name = name
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix=name)
        self.active = None
        self.closed = False

    @property
    def busy(self) -> bool:
        """Report whether a synchronous operation still owns the worker slot."""
        return self.active is not None

    async def run[T](self, operation: Callable[[], T]) -> T:
        # No executor backlog: caller retains bounded queues and schedules one job.
        """Execute a typed callback off-loop and drain it before propagating cancellation."""
        if self.busy or self.closed:
            raise RuntimeError("Worker has no submission credit")

        future = asyncio.get_running_loop().run_in_executor(self.executor, operation)
        self.active = future
        try:
            return await asyncio.shield(future)
        except asyncio.CancelledError:
            # Cancellation cannot roll back a synchronous transaction. Drain before
            # releasing the slot or allowing lifespan to dispose its engine.
            while not future.done():
                try:
                    await asyncio.shield(future)
                except asyncio.CancelledError:
                    continue
                except Exception:  # noqa: BLE001 - Consume worker failure while draining cancellation.
                    break

            if not future.cancelled():
                future.exception()

            raise
        finally:
            self.active = None

    async def close(self) -> None:
        """Wait for active work before shutting down the executor."""
        self.closed = True
        if self.active is not None:
            await asyncio.shield(self.active)

        self.executor.shutdown(wait=True, cancel_futures=False)


class SocketWriter:
    """Serialize all writes and closes through one bounded-time socket owner."""
    def __init__(self, timeout: float = 5) -> None:
        """Bind the send timeout and one lock shared by sends and socket closure."""
        self.timeout = timeout
        self.lock = asyncio.Lock()
        self.active = 0
        self.max_active = 0

    async def send(self, socket: WebSocket, text: str) -> None:
        """Send bounded UTF-8 text while holding the singleton writer lock."""
        if len(text.encode("utf-8")) > 16384:
            raise ValueError("Outbound message exceeds contract limit")

        async with self.lock:
            self.active += 1
            self.max_active = max(self.max_active, self.active)
            try:
                # wait_for cancels and awaits completion before the lock is released.
                await asyncio.wait_for(socket.send_text(text), self.timeout)
            finally:
                self.active -= 1

    async def close(self, socket: WebSocket, code: int, reason: str) -> None:
        """Close the socket under the same lock and timeout as ordinary writes."""
        async with self.lock:
            await asyncio.wait_for(socket.close(code=code, reason=reason), self.timeout)

    async def send_command(
        self,
        socket: WebSocket,
        prepare: Callable[[], Awaitable[dict[str, Any] | None]],
        validate: Callable[[dict[str, Any]], bool]
    ) -> bool:
        """Own the singleton writer before the durable marker; recheck at initiation."""
        from .protocol import encode
        async with self.lock:
            payload = await prepare()
            if payload is None:
                return False

            async def initiate() -> bool:
                """Revalidate authority immediately before initiating the prepared send."""
                if not validate(payload):
                    return False

                self.active += 1
                self.max_active = max(self.max_active, self.active)
                try:
                    await socket.send_text(encode(payload))
                    return True
                finally:
                    self.active -= 1

            return await asyncio.wait_for(initiate(), self.timeout)


class SettingsSchedule:
    """Track last-started settings version and its retry interval."""
    def __init__(self) -> None:
        """Start without a transmitted settings version or retry deadline."""
        self.version = None
        self.last_start = float("-inf")

    def should_send(self, version: int, acknowledged: int | None, now: float) -> bool:
        """Allow changed or overdue unacknowledged settings snapshots to be sent."""
        return (
            version != acknowledged
            and (
                version != self.version
                or now - self.last_start >= 5
            )
        )

    def started(self, version: int, now: float) -> None:
        """Record the version and monotonic time at transmission initiation."""
        self.version, self.last_start = version, now


class JobScheduler:
    """Two off-loop workers with bounded loop-owned submission slots.

    Data callbacks are serialized. Results retain mailbox credit until their
    originating writer sends or discards them. Read hints coalesce to one slot;
    authentication takes priority over a queued settings read.
    """
    def __init__(self) -> None:
        """Allocate independent data/read workers and bounded priority/read slots."""
        self.data = Worker("gateway-data")
        self.read = Worker("gateway-read")
        self.mailbox = Mailbox()
        self.wake_data = asyncio.Event()
        self.wake_read = asyncio.Event()
        self.ready_job = None
        self.auth_job = None
        self.settings_job = None
        self.closed = False
        self.tasks = []
        self.reservations = set()

    def start(self) -> None:
        """Start the data/read dispatch loops once for this scheduler lifetime."""
        if self.closed:
            raise RuntimeError("Scheduler is closed")

        if self.tasks:
            return

        self.tasks = [
            asyncio.create_task(self._data_loop()),
            asyncio.create_task(self._read_loop())
        ]

    def submit[T](
        self,
        kind: str,
        operation: Callable[[], T],
        completion: Callable[[T | Exception], None]
    ) -> bool:
        """Enqueue a synchronous callback and loop-owned completion if capacity permits."""
        if self.closed or not self.mailbox.admit(kind, (operation, completion)):
            return False

        self.wake_data.set()

        return True

    def reserve(self, kind: str) -> Reservation[Any] | None:
        """Loop-owned work/result credit, reclaimed on shutdown or rollback."""
        from michan_backend.commands.ports import Reservation
        if self.closed:
            return None

        credit = self.mailbox.reserve(kind)
        if credit is None:
            return None

        def transfer(value: Any) -> None:
            """Transfer reserved work to the data loop and remove caller ownership."""
            if self.closed:
                raise RuntimeError("Scheduler is closed")

            credit.enqueue(value)
            self.reservations.discard(reservation)
            self.wake_data.set()

        def release() -> None:
            """Reclaim a reservation during rollback, cancellation or shutdown."""
            credit.release()
            self.reservations.discard(reservation)

        reservation = Reservation(transfer, release)
        self.reservations.add(reservation)

        return reservation

    async def ready[T](self, operation: Callable[[], T]) -> T:
        """Run connection preparation through the dedicated data-worker priority slot."""
        if self.closed or self.ready_job is not None:
            raise RuntimeError("Ready slot unavailable")

        future = asyncio.get_running_loop().create_future()
        self.ready_job = operation, future
        self.wake_data.set()

        return await asyncio.shield(future)

    def submit_prepared[T](
        self,
        kind: str,
        prepare: Callable[[], Callable[[], T]],
        completion: Callable[[T | Exception], None]
    ) -> bool:
        """Reserve queue/result capacity before synchronously preparing the attempt."""
        slot = []
        if self.closed or not self.mailbox.admit(kind, slot):
            return False

        # No await: reserve work/result credit before creating the attempt.
        try:
            operation = prepare()
        except BaseException:
            # Preparation is synchronous: the reserved item is still the tail.
            target = self.mailbox.queue(kind)
            assert target.pop() is slot
            self.mailbox.release()
            raise

        slot.extend((operation, completion))
        self.wake_data.set()

        return True

    async def read_job[T](self, kind: str, operation: Callable[[], T]) -> T:
        """Run a typed auth/settings read in its bounded read-worker slot."""
        attr = "auth_job" if kind == "auth" else "settings_job"
        if self.closed or getattr(self, attr) is not None:
            raise RuntimeError("Read slot unavailable")

        future = asyncio.get_running_loop().create_future()
        setattr(self, attr, (operation, future))
        future.add_done_callback(lambda done: None if done.cancelled() else done.exception())
        self.wake_read.set()

        return await asyncio.shield(future)

    async def _execute[T](
        self,
        worker: Worker,
        job: tuple[Callable[[], T], asyncio.Future[T]]
    ) -> None:
        """Deliver a worker result or exception to its owning future exactly once."""
        operation, future = job
        try:
            result = await worker.run(operation)
        except Exception as error:  # noqa: BLE001 - Transfer worker failure to its owning request.
            if not future.done():
                future.set_exception(error)
        else:
            if not future.done():
                future.set_result(result)

    async def _data_loop(self) -> None:
        """Serialize admitted mutations and transfer result-credit ownership to completion."""
        while not self.closed:
            self.wake_data.clear()
            if self.ready_job:
                job, self.ready_job = self.ready_job, None
                await self._execute(self.data, job)
                continue

            item = self.mailbox.pop()
            if item is None:
                await self.wake_data.wait()
                continue

            _, (operation, completion) = item
            try:
                result = await self.data.run(operation)
            except Exception as error:  # noqa: BLE001 - Completion owns safe wire error mapping.
                result = error

            # Completion executes on the loop; it owns release of result credit.
            try:
                completion(result)
            except Exception:  # noqa: BLE001 - Release credit if completion cannot enqueue a result.
                self.mailbox.release()

    async def _read_loop(self) -> None:
        """Run authentication before queued settings reads without a hidden backlog."""
        while not self.closed:
            self.wake_read.clear()
            if self.auth_job:
                job, self.auth_job = self.auth_job, None
            elif self.settings_job:
                job, self.settings_job = self.settings_job, None
            else:
                await self.wake_read.wait()
                continue

            await self._execute(self.read, job)

    async def close(self) -> None:
        """Cancel waiting slots, drain active operations and close both workers."""
        self.closed = True
        for reservation in tuple(self.reservations):
            reservation.release()

        self.mailbox.discard_queued()
        for attr in ("ready_job", "auth_job", "settings_job"):
            job = getattr(self, attr)
            if job:
                job[1].cancel()
                setattr(self, attr, None)

        self.wake_data.set()
        self.wake_read.set()
        await asyncio.gather(*self.tasks)
        await self.data.close()
        await self.read.close()
