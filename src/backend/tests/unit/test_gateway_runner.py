from michan_backend.gateway.runner import options
from tests.unit.test_configuration import config


def test_supported_transport_profile():
    value = options(config())
    assert value["workers"] == 1 and not value["reload"]
    assert value["ws"] == "websockets"
    assert (value["ws_max_size"], value["ws_max_queue"]) == (16384, 16)
    assert value["ws_ping_interval"] is value["ws_ping_timeout"] is None
    assert not value["ws_per_message_deflate"]
    assert not value["access_log"] and not value["proxy_headers"]
    assert options(config(forwarded_allow_ips="127.0.0.1"))["proxy_headers"]
