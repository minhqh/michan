"""DRAFT-MOCK observations invoke the trusted internal service."""

from tests.dashboard_support import event


def feed(service, clock, **changes):
    return service.ingest(event(clock, **changes))
