from cryptobank import create_app
from cryptobank import db as database
from cryptobank.demo import DEMO_PASSWORD, seed_demo_data
from cryptobank.ledger import verify_chain


def _config(tmp_path, **extra):
    return {
        'TESTING': True,
        'SECRET_KEY': 'test-secret',
        'DATABASE': str(tmp_path / 'demo.db'),
        'PASSWORD_HASH_METHOD': 'pbkdf2:sha256:1000',
        **extra,
    }


def test_seed_demo_data_creates_a_valid_ledger_and_is_idempotent(tmp_path):
    app = create_app(_config(tmp_path))
    with app.app_context():
        db = database.get_db()
        assert seed_demo_data(db) is True
        assert seed_demo_data(db) is False  # refuses to seed a non-empty database
        assert verify_chain(db).ok
        assert database.get_user_by_username('demo_admin')['is_admin'] == 1


def test_demo_mode_seeds_on_startup_and_shows_credentials(tmp_path):
    app = create_app(_config(tmp_path, DEMO_MODE=True))
    with app.app_context():
        assert database.get_user_by_username('alice') is not None
    page = app.test_client().get('/login').get_data(as_text=True)
    assert 'Public demo' in page and DEMO_PASSWORD in page


def test_demo_banner_hidden_by_default(app, client):
    assert 'Public demo' not in client.get('/login').get_data(as_text=True)
