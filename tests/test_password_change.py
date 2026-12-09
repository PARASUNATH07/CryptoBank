import time

import pyotp

from cryptobank import db as database
from tests.conftest import PASSWORD, csrf, login

NEW = 'brand-new-pass'


def _post(client, **data):
    with client.session_transaction() as session:
        token = session['csrf_token']
    return client.post('/security/password', data={**data, 'csrf_token': token})


def _change(client, **extra):
    fields = {'current_password': PASSWORD, 'new_password': NEW, 'confirm_password': NEW}
    return _post(client, **{**fields, **extra})


def _user(app, name):
    with app.app_context():
        return dict(database.get_user_by_username(name))


def test_change_password_success(app, client):
    login(client, 'alice')
    client.get('/security/password')
    response = _change(client)
    assert response.status_code == 302
    assert client.get('/customer/dashboard').status_code == 200  # this session stays signed in

    fresh = app.test_client()
    assert login(fresh, 'alice').headers['Location'].endswith('/login')  # old password rejected
    assert fresh.post(
        '/login', data={'username': 'alice', 'password': 'brand-new-pass', 'csrf_token': csrf(fresh)}
    ).headers['Location'].endswith('/customer/dashboard')


def test_change_password_signs_out_other_sessions(app, client):
    other = app.test_client()
    login(other, 'alice')
    assert other.get('/customer/dashboard').status_code == 200

    login(client, 'alice')
    _change(client)

    assert other.get('/customer/dashboard').status_code == 302  # redirected to login
    assert client.get('/customer/dashboard').status_code == 200


def test_change_password_rejects_bad_input(app, client):
    login(client, 'alice')
    before = _user(app, 'alice')['password_hash']
    client.get('/security/password')
    for fields in (
        {'current_password': 'wrong-password', 'new_password': 'brand-new-pass', 'confirm_password': 'brand-new-pass'},
        {'current_password': PASSWORD, 'new_password': 'brand-new-pass', 'confirm_password': 'different-pass'},
        {'current_password': PASSWORD, 'new_password': PASSWORD, 'confirm_password': PASSWORD},
        {'current_password': PASSWORD, 'new_password': 'short', 'confirm_password': 'short'},
    ):
        assert _post(client, **fields).status_code == 302
    assert _user(app, 'alice')['password_hash'] == before


def test_change_password_is_throttled(app, client):
    login(client, 'alice')
    client.get('/security/password')
    for _ in range(app.config['LOGIN_MAX_ATTEMPTS']):
        _change(client, current_password='wrong-password')
    response = _change(client)
    assert response.status_code == 429


def test_change_password_requires_login(client):
    assert client.get('/security/password').status_code == 302


def test_change_password_requires_mfa_code_when_enabled(app, client):
    login(client, 'alice')
    client.get('/security/mfa')
    with client.session_transaction() as session:
        secret = session['pending_mfa_secret']
        token = session['csrf_token']
    client.post('/security/mfa', data={'action': 'enable', 'code': pyotp.TOTP(secret).now(), 'csrf_token': token})

    before = _user(app, 'alice')['password_hash']
    _change(client)
    assert _user(app, 'alice')['password_hash'] == before  # no MFA code supplied

    code = pyotp.TOTP(secret).at(time.time() + 30)
    _change(client, mfa_code=code)
    assert _user(app, 'alice')['password_hash'] != before


def test_employee_password_change_is_audited(app, login_as):
    staff = login_as('staff')
    with staff.session_transaction() as session:
        token = session['csrf_token']
    staff.post('/security/password', data={
        'current_password': PASSWORD, 'new_password': 'brand-new-pass',
        'confirm_password': 'brand-new-pass', 'csrf_token': token,
    })
    admin = login_as('boss')
    assert 'changed own password' in admin.get('/admin/audit').get_data(as_text=True)
