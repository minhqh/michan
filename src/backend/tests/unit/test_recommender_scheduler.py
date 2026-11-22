import asyncio
from types import SimpleNamespace

from michan_backend.recommender.scheduler import RecommenderScheduler


def test_single_flight_clean_shutdown_and_no_late_apply():
    async def exercise():
        entered, release = asyncio.Event(), asyncio.Event()
        calls = []

        class Client:
            settings = SimpleNamespace(recommend_url="http://unused")

            async def recommend(self, history):
                calls.append("http")
                entered.set()
                await release.wait()
                return object()

        service = SimpleNamespace(history=list, accept=lambda _: calls.append("apply"), tick=lambda: None)
        runner = RecommenderScheduler(service, Client())
        runner.start()
        runner.start()
        await asyncio.wait_for(entered.wait(), 2)
        await runner.cycle()
        closing = asyncio.create_task(runner.close())
        await asyncio.sleep(.01)
        assert not closing.done()
        release.set()
        await asyncio.wait_for(closing, 2)
        assert calls == ["http"] and runner.tasks == [] and not runner.running
    asyncio.run(exercise())


def test_missing_configuration_and_failure_isolation():
    async def exercise():
        def broken():
            raise ValueError("private history")
        runner = RecommenderScheduler(SimpleNamespace(history=broken, tick=lambda: None),
                                     SimpleNamespace(settings=SimpleNamespace(recommend_url=None)))
        runner.start()
        assert len(runner.tasks) == 1
        await runner.cycle()
        assert not runner.running
        await runner.close()
    asyncio.run(exercise())
