import pytest
from flask import request

from cryptobank import create_app


def _app(proxy_count):
    app = create_app({'TESTING': True, 'SECRET_KEY': 'test-secret', 'TRUSTED_PROXY_COUNT': proxy_count})

    @app.get('/client-ip')
    def client_ip():
        return request.remote_addr

    return app


def test_forwarded_ip_is_ignored_without_trusted_proxy():
    client = _app(0).test_client()
    response = client.get(
        '/client-ip', headers={'X-Forwarded-For': '203.0.113.9'}, environ_base={'REMOTE_ADDR': '10.0.0.1'}
    )
    assert response.text == '10.0.0.1'


def test_forwarded_ip_is_used_with_one_trusted_proxy():
    client = _app(1).test_client()
    response = client.get(
        '/client-ip', headers={'X-Forwarded-For': '203.0.113.9'}, environ_base={'REMOTE_ADDR': '10.0.0.1'}
    )
    assert response.text == '203.0.113.9'


def test_invalid_proxy_count_has_a_clear_error(monkeypatch):
    monkeypatch.setenv('CRYPTO_BANK_TRUSTED_PROXY_COUNT', 'two')
    with pytest.raises(RuntimeError, match='non-negative integer'):
        create_app({'TESTING': True, 'SECRET_KEY': 'test-secret'})
