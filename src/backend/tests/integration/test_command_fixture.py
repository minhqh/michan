def test_independent_database_connections_and_current_fixture(
    independent_connections, command_context
):
    with independent_connections() as (first, second):
        assert first.exec_driver_sql("SELECT 1").scalar_one() == 1
        assert second.exec_driver_sql("SELECT 1").scalar_one() == 1
    assert command_context["led_alert"]["state"] == "INACTIVE"
    assert command_context["clock_status"] == "TRUSTED"
