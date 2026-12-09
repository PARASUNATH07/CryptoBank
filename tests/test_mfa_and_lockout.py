import re
import time

import pyotp

from cryptobank import db as database
from tests.conftest import PASSWORD, csrf, login


def test_mfa_requires_a_totp_code_after_enrolment(app, client):
    login(client, 'alice')
    client.get('/security/mfa')
    with client.session_transaction() as session:
        secret = session['pending_mfa_secret']
        token = session['csrf_token']
    response = client.post(
        '/security/mfa',
        data={'action': 'enable', 'code': pyotp.TOTP(secret).now(), 'csrf_token': token},
    )
    assert response.status_code == 200
    assert 'Save these recovery codes now' in response.get_data(as_text=True)
    with app.app_context():
        user = database.get_user_by_username('alice')
        assert user['mfa_secret'] != secret
        assert user['mfa_last_step'] is not None

    client.post('/logout', data={'csrf_token': csrf(client)})
    response = client.post('/login', data={'username': 'alice', 'password': PASSWORD, 'csrf_token': csrf(client)})
    assert response.status_code == 302
    with client.session_transaction() as session:
        assert 'user_id' not in session

    response = client.post(
        '/login',
        data={
            'username': 'alice',
            'password': PASSWORD,
            'mfa_code': pyotp.TOTP(secret).at(time.time() + 30),
            'csrf_token': csrf(client),
        },
    )
    assert response.status_code == 302
    with client.session_transaction() as session:
        assert session['user_id']


def test_totp_code_cannot_be_replayed(app, client):
    login(client, 'alice')
    client.get('/security/mfa')
    with client.session_transaction() as session:
        secret = session['pending_mfa_secret']
        token = session['csrf_token']
    client.post('/security/mfa', data={'action': 'enable', 'code': pyotp.TOTP(secret).now(), 'csrf_token': token})
    client.post('/logout', data={'csrf_token': csrf(client)})

    code = pyotp.TOTP(secret).at(time.time() + 30)
    response = client.post(
        '/login', data={'username': 'alice', 'password': PASSWORD, 'mfa_code': code, 'csrf_token': csrf(client)}
    )
    assert response.status_code == 302
    client.post('/logout', data={'csrf_token': csrf(client)})
    client.post(
        '/login', data={'username': 'alice', 'password': PASSWORD, 'mfa_code': code, 'csrf_token': csrf(client)}
    )
    with client.session_transaction() as session:
        assert 'user_id' not in session


def test_recovery_code_can_only_be_used_once(app, client):
    login(client, 'alice')
    client.get('/security/mfa')
    with client.session_transaction() as session:
        secret = session['pending_mfa_secret']
        token = session['csrf_token']
    response = client.post(
        '/security/mfa', data={'action': 'enable', 'code': pyotp.TOTP(secret).now(), 'csrf_token': token}
    )
    recovery_code = re.search(r'<code class="me-2">([A-F0-9]{16})</code>', response.get_data(as_text=True)).group(1)
    client.post('/logout', data={'csrf_token': csrf(client)})
    client.post(
        '/login',
        data={'username': 'alice', 'password': PASSWORD, 'mfa_code': recovery_code, 'csrf_token': csrf(client)},
    )
    with client.session_transaction() as session:
        assert session['user_id']
    client.post('/logout', data={'csrf_token': csrf(client)})
    client.post(
        '/login',
        data={'username': 'alice', 'password': PASSWORD, 'mfa_code': recovery_code, 'csrf_token': csrf(client)},
    )
    with client.session_transaction() as session:
        assert 'user_id' not in session


def test_failed_login_locks_the_account(app, client):
    app.config.update(LOGIN_MAX_ATTEMPTS=1, ACCOUNT_LOCKOUT_SECONDS=60)
    client.post('/login', data={'username': 'alice', 'password': 'wrong-password', 'csrf_token': csrf(client)})
    with app.app_context():
        assert database.get_user_by_username('alice')['locked_until'] is not None


def test_locked_account_rejects_correct_password_without_extending_lock(app, client):
    app.config.update(LOGIN_MAX_ATTEMPTS=1, ACCOUNT_LOCKOUT_SECONDS=60)
    client.post('/login', data={'username': 'alice', 'password': 'wrong-password', 'csrf_token': csrf(client)})
    with app.app_context():
        locked_until = database.get_user_by_username('alice')['locked_until']
    client.post('/login', data={'username': 'alice', 'password': PASSWORD, 'csrf_token': csrf(client)})
    with app.app_context():
        assert database.get_user_by_username('alice')['locked_until'] == locked_until


def test_successful_login_after_expiry_clears_lock_state(app, client):
    with app.app_context():
        database.get_db().execute(
            "UPDATE users SET failed_login_count = 3, "
            "locked_until = '2000-01-01T00:00:00+00:00' WHERE username = 'alice'"
        )
    response = login(client, 'alice')
    assert response.status_code == 302
    with app.app_context():
        user = database.get_user_by_username('alice')
        assert user['failed_login_count'] == 0
        assert user['locked_until'] is None
