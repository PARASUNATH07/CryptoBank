import pytest

from cryptobank import create_app
from tests.conftest import PASSWORD, csrf, login, post


def test_signup_creates_customer_with_wallet(app, client):
    response = post(client, '/signup', username='newuser', password='long-password')
    assert response.status_code == 302 and '/login' in response.headers['Location']
    from tests.conftest import wallet_of
    wallet = wallet_of(app, 'newuser')
    assert wallet['balance_cents'] == 0 and wallet['wallet_id'].startswith('W')


@pytest.mark.parametrize('username, password', [('ab', 'long-password'), ('bad name', 'long-password'),
                                                ('okname', 'short')])
def test_signup_validation(client, username, password):
    response = post(client, '/signup', username=username, password=password)
    assert response.status_code == 302 and '/signup' in response.headers['Location']


def test_signup_rejects_duplicate_username_case_insensitively(client):
    response = post(client, '/signup', username='ALICE', password='long-password')
    assert '/signup' in response.headers['Location']


def test_login_redirects_by_role(app):
    for username, target in (('alice', '/customer/dashboard'), ('staff', '/employee/dashboard')):
        client = app.test_client()
        assert login(client, username).headers['Location'].endswith(target)


def test_login_error_message_does_not_reveal_which_part_was_wrong(client):
    messages = []
    for username, password in (('alice', 'wrong-password'), ('nobody', PASSWORD)):
        response = login(client, username, password)
        assert response.status_code == 302
        messages.append(client.get('/login').get_data(as_text=True))
    assert all('Invalid username or password' in page for page in messages)


def test_login_is_locked_after_repeated_failures(client):
    for _ in range(5):
        login(client, 'alice', 'wrong-password')
    response = login(client, 'alice', PASSWORD)  # even the right password is refused while locked
    assert response.status_code == 429
    other = login(client, 'bob', PASSWORD)  # other usernames from the same client are unaffected
    assert other.status_code == 302


def test_successful_login_clears_failure_count(client):
    for _ in range(4):
        login(client, 'alice', 'wrong-password')
    assert login(client, 'alice', PASSWORD).status_code == 302
    client.post('/logout', data={'csrf_token': csrf(client)})
    for _ in range(4):
        login(client, 'alice', 'wrong-password')
    assert login(client, 'alice', PASSWORD).status_code == 302


def test_session_is_rotated_on_login(client):
    old_token = csrf(client)
    login(client, 'alice')
    with client.session_transaction() as session:
        assert session['csrf_token'] != old_token


def test_logout_requires_post_and_clears_session(login_as):
    client = login_as('alice')
    assert client.get('/logout').status_code == 405
    with client.session_transaction() as session:
        token = session['csrf_token']
    assert client.post('/logout', data={'csrf_token': token}).status_code == 302
    assert client.get('/customer/dashboard').status_code == 302


def test_deleted_account_session_is_invalidated(app, login_as):
    client = login_as('alice')
    with app.app_context():
        from cryptobank import db as database
        db = database.get_db()
        db.execute('DELETE FROM wallets WHERE user_id = (SELECT id FROM users WHERE username = ?)', ('alice',))
        db.execute('DELETE FROM users WHERE username = ?', ('alice',))
    assert client.get('/customer/dashboard').status_code == 302


def test_post_without_csrf_token_is_rejected(client):
    assert client.post('/signup', data={'username': 'valid_user', 'password': 'password-123'}).status_code == 400


def test_post_with_non_ascii_csrf_token_is_rejected_not_crashing(client):
    client.get('/login')
    response = client.post('/login', data={'username': 'a', 'password': 'b', 'csrf_token': 'é'})
    assert response.status_code == 400


def test_secret_key_is_required_outside_debug_and_tests(monkeypatch, tmp_path):
    monkeypatch.delenv('CRYPTO_BANK_SECRET_KEY', raising=False)
    monkeypatch.delenv('FLASK_DEBUG', raising=False)
    monkeypatch.setattr('cryptobank.load_dotenv', lambda *_a, **_k: None)
    with pytest.raises(RuntimeError, match='CRYPTO_BANK_SECRET_KEY'):
        create_app({'DATABASE': str(tmp_path / 'x.db')})


def test_security_headers_present(client):
    response = client.get('/')
    assert response.headers['X-Content-Type-Options'] == 'nosniff'
    assert response.headers['X-Frame-Options'] == 'DENY'
    assert "default-src 'self'" in response.headers['Content-Security-Policy']


def test_protected_pages_disable_caching_but_public_pages_do_not(client, login_as):
    assert 'no-store' not in client.get('/login').headers.get('Cache-Control', '')
    response = login_as('alice').get('/customer/dashboard')
    assert response.status_code == 200 and 'no-store' in response.headers['Cache-Control']


def test_error_pages_render(client):
    assert client.get('/does-not-exist').status_code == 404
