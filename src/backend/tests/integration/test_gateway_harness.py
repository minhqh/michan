
def test_real_http_and_private_ipc(gateway_host):
    headers = gateway_host.login()
    assert gateway_host.http.get('/api/v1/gateways', headers=headers).status_code == 200
    assert gateway_host.command('snapshot')['connection'] == ['UNKNOWN', None]
    assert gateway_host.command('advance', monotonic=0, wall=0)['ok']


def test_failed_stop_ipc_still_reaps_owned_child():
    from queue import Empty
    from types import SimpleNamespace

    import pytest

    from tests.gateway_transport_support import GatewayHost
    cleaned = []
    child = SimpleNamespace(poll=lambda: None, kill=lambda: cleaned.append("kill"),
                            wait=lambda timeout: cleaned.append("wait"),
                            stdin=SimpleNamespace(close=lambda: cleaned.append("stdin")),
                            stdout=SimpleNamespace(close=lambda: cleaned.append("stdout")))
    host = GatewayHost.__new__(GatewayHost)
    host.process = child
    host.http = SimpleNamespace(close=lambda: cleaned.append("http"))
    host.reader = SimpleNamespace(join=lambda timeout: cleaned.append("reader"))
    host.log = SimpleNamespace(close=lambda: cleaned.append("log"))
    def unavailable(action):
        raise Empty()
    host.command = unavailable
    with pytest.raises(Empty):
        host.stop()
    assert cleaned == ["kill", "wait", "http", "stdin", "reader", "stdout", "log"]
    assert host.process is None
