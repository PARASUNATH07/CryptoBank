"""Regression tests for MFA edge cases, session expiry, IP throttling, error pages and audit context."""

import re
import time
from datetime import UTC, datetime, timedelta

import pyotp

from cryptobank import __main__ as entrypoint
from cryptobank import create_app
from cryptobank import db as database
from tests.conftest import PASSWORD, csrf, login, post


def enable_mfa(client):
    """Enrol the logged-in ``client`` in MFA; return ``(secret, recovery_codes)``."""
    client.get('/security/mfa')
    with client.session_transaction() as session:
        secret = session['pending_mfa_secret']
    response = post(client, '/security/mfa', action='enable', code=pyotp.TOTP(secret).now())
    codes = re.findall(r'<code class="me-2">([A-F0-9]{16})</code>', response.get_data(as_text=True))
    assert len(codes) == 10
    return secret, codes


def logged_in(client):
    with client.session_transaction() as session:
        return 'user_id' in session


def test_undecryptable_mfa_secret_fails_login_instead_of_crashing(app):
    """After SECRET_KEY rotation the stored MFA secret cannot be decrypted (documented: re-enrol)."""
    client = app.test_client()
    login(client, 'alice')
    secret, _ = enable_mfa(client)

    rotated = create_app({
        'TESTING': True,
        'SECRET_KEY': 'a-different-secret',
        'DATABASE': app.config['DATABASE'],
        'PASSWORD_HASH_METHOD': 'pbkdf2:sha256:1000',
    })
    other = rotated.test_client()
    response = post(other, '/login', username='alice', password=PASSWORD, mfa_code=pyotp.TOTP(secret).now())
    assert response.status_code == 302
    assert response.headers['Location'].endswith('/login')
    assert not logged_in(other)


def test_non_ascii_authenticator_code_is_rejected_not_a_server_error(app):
    client = app.test_client()
    login(client, 'alice')
    enable_mfa(client)
    other = app.test_client()
    non_ascii_code = '\u00e9' * 6
    response = post(other, '/login', username='alice', password=PASSWORD, mfa_code=non_ascii_code)
    assert response.status_code == 302
    assert not logged_in(other)


def test_mfa_cannot_be_re_enrolled_from_a_stale_session(app):
    """A session that saw the setup page before MFA was enabled must not be able to swap the secret."""
    first = app.test_client()
    login(first, 'alice')
    first.get('/security/mfa')  # first session now holds its own pending secret
    with first.session_transaction() as session:
        stale_secret = session['pending_mfa_secret']

    second = app.test_client()
    login(second, 'alice')
    enable_mfa(second)
    with app.app_context():
        stored = database.get_user_by_username('alice')['mfa_secret']

    post(first, '/security/mfa', action='enable', code=pyotp.TOTP(stale_secret).now())
    assert 'already enabled' in first.get('/security/mfa').get_data(as_text=True)
    with app.app_context():
        assert database.get_user_by_username('alice')['mfa_secret'] == stored


def test_locked_account_does_not_burn_a_recovery_code(app):
    client = app.test_client()
    login(client, 'alice')
    _, codes = enable_mfa(client)

    locked_until = (datetime.now(UTC) + timedelta(hours=1)).isoformat(timespec='seconds')
    with app.app_context():
        database.get_db().execute('UPDATE users SET locked_until = ? WHERE username = ?', (locked_until, 'alice'))
    other = app.test_client()
    post(other, '/login', username='alice', password=PASSWORD, mfa_code=codes[0])
    assert not logged_in(other)

    with app.app_context():
        database.get_db().execute('UPDATE users SET locked_until = NULL, failed_login_count = 0')
    again = app.test_client()
    post(again, '/login', username='alice', password=PASSWORD, mfa_code=codes[0])
    assert logged_in(again)


def test_wrong_current_password_does_not_burn_a_recovery_code(app):
    client = app.test_client()
    login(client, 'alice')
    _, codes = enable_mfa(client)
    fields = {'new_password': 'brand-new-pass-1', 'confirm_password': 'brand-new-pass-1', 'mfa_code': codes[0]}

    post(client, '/security/password', current_password='not-my-password', **fields)
    response = post(client, '/security/password', current_password=PASSWORD, **fields)
    assert response.status_code == 302
    assert response.headers['Location'].endswith('/security/mfa')


def test_unhandled_error_renders_friendly_page_without_details(app):
    app.config['PROPAGATE_EXCEPTIONS'] = False

    @app.route('/boom')
    def boom():
        raise RuntimeError('secret internal detail')

    response = app.test_client().get('/boom')
    body = response.get_data(as_text=True)
    assert response.status_code == 500
    assert 'secret internal detail' not in body
    assert 'Traceback' not in body
    assert 'Back to home' in body


def test_session_cookie_is_persistent_and_idle_expiry_is_enforced(app):
    client = app.test_client()
    csrf_token = csrf(client)
    response = client.post('/login', data={'username': 'alice', 'password': PASSWORD, 'csrf_token': csrf_token})
    cookie = next(h for h in response.headers.getlist('Set-Cookie') if h.startswith('session='))
    assert 'Expires=' in cookie
    assert client.get('/customer/dashboard').status_code == 200

    app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(seconds=-1)  # everything signed so far is now too old
    response = client.get('/customer/dashboard')
    assert response.status_code == 302
    assert response.headers['Location'].endswith('/login')


def test_default_session_lifetime_is_thirty_minutes(app):
    assert app.config['PERMANENT_SESSION_LIFETIME'] == timedelta(minutes=30)


def test_ip_wide_throttle_blocks_password_spraying_across_usernames(tmp_path):
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'k',
        'DATABASE': str(tmp_path / 'spray.db'),
        'LOGIN_IP_MAX_ATTEMPTS': 4,
    })
    client = app.test_client()
    for index in range(4):
        response = post(client, '/login', username=f'nobody{index}', password='guess-guess')
        assert response.status_code == 302
    blocked = post(client, '/login', username='someone-new', password='guess-guess')
    assert blocked.status_code == 429

    elsewhere = client.post(
        '/login',
        data={'username': 'nobody9', 'password': 'x', 'csrf_token': csrf(client)},
        environ_overrides={'REMOTE_ADDR': '198.51.100.20'},
    )
    assert elsewhere.status_code == 302


def test_audit_log_shows_ip_address_and_user_agent(app, login_as):
    boss = login_as('boss')
    response = boss.post(
        '/admin/add_employee',
        data={'username': 'newstaff', 'password': 'long-enough-1', 'csrf_token': csrf(boss)},
        environ_overrides={'REMOTE_ADDR': '203.0.113.7'},
        headers={'User-Agent': 'unit-test-agent/1.0'},
    )
    assert response.status_code == 302
    page = boss.get('/admin/audit').get_data(as_text=True)
    assert '203.0.113.7' in page
    assert 'unit-test-agent/1.0' in page


def test_extra_security_headers_are_sent(client):
    headers = client.get('/login').headers
    assert 'camera=()' in headers['Permissions-Policy']
    assert headers['Cross-Origin-Opener-Policy'] == 'same-origin'


def test_module_entrypoint_starts_the_dev_server(monkeypatch):
    calls = []

    class FakeApp:
        def run(self, **kwargs):
            calls.append(kwargs)

    monkeypatch.setattr(entrypoint, 'create_app', FakeApp)
    entrypoint.main()
    assert calls == [{'host': '127.0.0.1', 'port': 5000}]


def test_login_still_works_with_valid_totp_after_hardening(app):
    client = app.test_client()
    login(client, 'alice')
    secret, _ = enable_mfa(client)
    other = app.test_client()
    post(other, '/login', username='alice', password=PASSWORD, mfa_code=pyotp.TOTP(secret).at(time.time() + 30))
    assert logged_in(other)


def test_session_lifetime_is_configurable_and_validated(monkeypatch, tmp_path):
    import pytest

    config = {'TESTING': True, 'SECRET_KEY': 'k', 'DATABASE': str(tmp_path / 'cfg.db')}
    monkeypatch.setenv('CRYPTO_BANK_SESSION_MINUTES', '5')
    assert create_app(config).config['PERMANENT_SESSION_LIFETIME'] == timedelta(minutes=5)
    for bad in ('0', '-3', 'soon'):
        monkeypatch.setenv('CRYPTO_BANK_SESSION_MINUTES', bad)
        with pytest.raises(RuntimeError, match='CRYPTO_BANK_SESSION_MINUTES'):
            create_app(config)
