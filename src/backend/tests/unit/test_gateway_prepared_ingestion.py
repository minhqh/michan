"""Admission timestamp survives queue delay and transaction retries (002 reuse)."""
from michan_backend.dashboard.ingestion import prepare_ingestion
from tests.dashboard_support import event


def test_queue_delay_preserves_original_admission(dashboard, fake_clock):
    original = fake_clock.utcnow()
    attempt = prepare_ingestion(event(fake_clock), original)
    fake_clock.advance(wall_seconds=31)
    result = dashboard.ingest_prepared(attempt)
    assert result["disposition"] == "ACCEPTED"
    assert result["event"]["received_at"] == original
    assert dashboard.ingest_prepared(attempt)["event"] == result["event"]


def test_prepared_rejection_keeps_attempt_identity(dashboard, fake_clock):
    attempt = prepare_ingestion({"unexpected": True}, fake_clock.utcnow())
    fake_clock.advance(wall_seconds=31)
    result = dashboard.ingest_prepared(attempt)
    assert result["disposition"] == "INVALID_ENVELOPE"
    assert result["attempt_id"] == attempt.attempt_id
    assert result["received_at"] == attempt.received_at
