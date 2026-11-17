import asyncio

import pytest

from michan_backend.events.hub import TYPES, EventHub


def test_bounded_queue_overflow_and_cleanup(fake_clock):
    async def scenario():
        hub = EventHub(fake_clock)
        hub.start()
        subscriber = hub.subscribe("home", TYPES)
        for number in range(65):
            hub._publish("sensor.updated", str(number), None, None)
        assert subscriber.overflow and subscriber.queue.qsize() == 64
        hub.remove(subscriber)
        assert not hub.subscribers
        hub.close()

    asyncio.run(scenario())


def test_per_user_connection_limit(fake_clock):
    hub = EventHub(fake_clock)
    hub.subscribe("home", TYPES)
    hub.subscribe("home", TYPES)
    with pytest.raises(ValueError, match="CONNECTION_LIMIT"):
        hub.subscribe("home", TYPES)
    assert len(hub.subscribers) == 2
