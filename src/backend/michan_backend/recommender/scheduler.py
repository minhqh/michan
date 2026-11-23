"""Single-flight analysis and independent due-schedule lifecycle tasks."""

import asyncio
import logging

from sqlalchemy.exc import DBAPIError
from starlette.concurrency import run_in_threadpool

from michan_backend.common.db import DataIntegrityError, StorageUnavailable
from michan_backend.common.errors import Problem

from .client import RecommendClient, RecommendUnavailable
from .service import RecommenderService

logger = logging.getLogger(__name__)
FAILURES = (RecommendUnavailable, Problem, DataIntegrityError, StorageUnavailable, DBAPIError, ValueError)


class RecommenderScheduler:
    """Own and drain both loops before Gateway shutdown or database disposal."""

    def __init__(self, service: RecommenderService, client: RecommendClient) -> None:
        """Construct dormant tasks; start only inside application lifespan."""
        self.service, self.client = service, client
        self.tasks: list[asyncio.Task] = []
        self.stopping = asyncio.Event()
        self.running = False

    async def cycle(self) -> None:
        """Skip overlapping analysis; HTTP is outside SQL and off the ASGI worker."""
        if self.running or self.stopping.is_set():
            return
        self.running = True
        try:
            history = await run_in_threadpool(self.service.history)
            response = await self.client.recommend(history)
            if not self.stopping.is_set():
                await run_in_threadpool(self.service.accept, response)
        except FAILURES as error:
            # Do not stringify exceptions: drivers and HTTP errors can hold secrets.
            logger.warning(str(error) if isinstance(error, RecommendUnavailable)
                           else "RECOMMENDER_CYCLE_UNAVAILABLE")
        finally:
            self.running = False

    async def _pause(self, seconds: float) -> None:
        """Wait for the cadence or an immediate graceful stop."""
        try:
            await asyncio.wait_for(self.stopping.wait(), timeout=seconds)
        except TimeoutError:
            pass

    async def _analyze(self) -> None:
        """Analyze every five minutes; skip missed cadence slots without catch-up."""
        loop = asyncio.get_running_loop()
        deadline = loop.time()
        while not self.stopping.is_set():
            await self.cycle()
            deadline += 300
            if deadline <= loop.time():
                deadline = loop.time() + 300
            await self._pause(max(0, deadline - loop.time()))

    async def _schedules(self) -> None:
        """Evaluate persisted due times independently of slow AI requests."""
        while not self.stopping.is_set():
            await self._pause(1)
            if self.stopping.is_set():
                break
            try:
                await run_in_threadpool(self.service.tick)
            except FAILURES:
                logger.warning("RECOMMENDER_SCHEDULE_UNAVAILABLE")

    def start(self) -> None:
        """Start at most one loop of each kind per single-worker application."""
        if self.tasks:
            return
        self.stopping.clear()
        self.tasks.append(asyncio.create_task(self._schedules()))
        if self.client.settings.recommend_url:
            self.tasks.append(asyncio.create_task(self._analyze()))

    async def close(self) -> None:
        """Finish bounded in-flight work; never leave a transaction worker behind."""
        self.stopping.set()
        await asyncio.gather(*self.tasks)
        self.tasks.clear()
