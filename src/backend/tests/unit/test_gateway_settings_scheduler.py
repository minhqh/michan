def test_latest_version_does_not_wait_for_old_receipt():
    from michan_backend.gateway.scheduler import SettingsSchedule
    schedule = SettingsSchedule()
    assert schedule.should_send(1, None, 0)
    schedule.started(1, 0)
    assert not schedule.should_send(1, None, 4.999)
    assert schedule.should_send(1, None, 5)
    assert schedule.should_send(3, None, 0.1)
    schedule.started(3, 0.1)
    assert not schedule.should_send(3, 3, 99)
    assert schedule.should_send(4, 3, 99)
