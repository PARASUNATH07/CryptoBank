import pytest

from cryptobank import create_app
from cryptobank import db as database

PASSWORD = 'password-123'


@pytest.fixture()
def app(tmp_path):
    app = create_app({
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'DATABASE': str(tmp_path / 'test.db'),
        'PASSWORD_HASH_METHOD': 'pbkdf2:sha256:1000',  # fast hashing for tests
        'PAGE_SIZE': 5,
    })
    with app.app_context():
        database.create_user('alice', PASSWORD)
        database.create_user('bob', PASSWORD)
        database.create_user('staff', PASSWORD, role='employee')
        database.create_user('boss', PASSWORD, role='employee', is_admin=True)
    return app


@pytest.fixture()
def client(app):
    return app.test_client()


def csrf(client):
    client.get('/login')
    with client.session_transaction() as session:
        return session['csrf_token']


def post(client, url, **data):
    """POST a form with a valid CSRF token."""
    return client.post(url, data={**data, 'csrf_token': csrf(client)})


def login(client, username, password=PASSWORD):
    return post(client, '/login', username=username, password=password)


@pytest.fixture()
def login_as(app):
    """Return a fresh logged-in client for ``username``."""
    def _login(username):
        client = app.test_client()
        response = login(client, username)
        assert response.status_code == 302
        return client
    return _login


def wallet_of(app, username):
    with app.app_context():
        return database.get_wallet_by_user(database.get_user_by_username(username)['id'])


def fund(app, username, cents):
    """Give ``username`` a balance via the real deposit-approval flow."""
    from cryptobank import ledger
    with app.app_context():
        db = database.get_db()
        user = database.get_user_by_username(username)
        admin = database.get_user_by_username('boss')
        ledger.create_deposit_request(db, user['id'], cents)
        request_id = db.execute('SELECT MAX(id) FROM money_requests').fetchone()[0]
        ledger.approve_deposit(db, request_id, admin['id'])
