"""CryptoBank: a Flask + SQLite demo of role-based wallets and a hash-linked ledger.

Educational project only. It is not a real cryptocurrency or financial system.
"""

import os
import secrets
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

BASE_DIR = Path(__file__).resolve().parent.parent


def trusted_proxy_count():
    raw_value = os.environ.get('CRYPTO_BANK_TRUSTED_PROXY_COUNT', '0')
    try:
        value = int(raw_value)
    except ValueError as error:
        raise RuntimeError('CRYPTO_BANK_TRUSTED_PROXY_COUNT must be a non-negative integer.') from error
    if value < 0:
        raise RuntimeError('CRYPTO_BANK_TRUSTED_PROXY_COUNT must be a non-negative integer.')
    return value


def session_lifetime():
    """Idle timeout for signed-in sessions (``CRYPTO_BANK_SESSION_MINUTES``, default 30)."""
    raw_value = os.environ.get('CRYPTO_BANK_SESSION_MINUTES', '30')
    try:
        minutes = int(raw_value)
    except ValueError as error:
        raise RuntimeError('CRYPTO_BANK_SESSION_MINUTES must be a positive integer.') from error
    if minutes < 1:
        raise RuntimeError('CRYPTO_BANK_SESSION_MINUTES must be a positive integer.')
    return timedelta(minutes=minutes)


def create_app(test_config=None):
    """Application factory.

    ``test_config`` overrides the defaults below (used by the test-suite).
    """
    load_dotenv(BASE_DIR / '.env')

    app = Flask(__name__)
    app.config.update(
        DATABASE=os.environ.get('CRYPTO_BANK_DATABASE') or str(BASE_DIR / 'database.db'),
        SECRET_KEY=os.environ.get('CRYPTO_BANK_SECRET_KEY'),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE='Lax',
        # Set CRYPTO_BANK_COOKIE_SECURE=1 when serving over HTTPS.
        SESSION_COOKIE_SECURE=os.environ.get('CRYPTO_BANK_COOKIE_SECURE') == '1',
        PERMANENT_SESSION_LIFETIME=session_lifetime(),
        MAX_CONTENT_LENGTH=64 * 1024,
        PASSWORD_HASH_METHOD='scrypt',  # noqa: S106 - name of a hashing algorithm, not a password
        LOGIN_MAX_ATTEMPTS=5,
        LOGIN_LOCKOUT_SECONDS=300,
        LOGIN_IP_MAX_ATTEMPTS=25,  # failures from one address (any usernames) before it is blocked
        ACCOUNT_LOCKOUT_SECONDS=900,
        MFA_ISSUER=os.environ.get('CRYPTO_BANK_MFA_ISSUER', 'CryptoBank'),
        TRUSTED_PROXY_COUNT=trusted_proxy_count(),
        PAGE_SIZE=25,
        # Public demo deployments: seed fake data into an empty database and show the demo logins.
        DEMO_MODE=os.environ.get('CRYPTO_BANK_DEMO') == '1',
    )
    if test_config:
        app.config.update(test_config)

    proxy_count = app.config['TRUSTED_PROXY_COUNT']
    if proxy_count:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=proxy_count, x_proto=proxy_count)

    if not app.config['SECRET_KEY']:
        if app.testing or app.debug:
            app.config['SECRET_KEY'] = secrets.token_hex(32)
        else:
            raise RuntimeError(
                'CRYPTO_BANK_SECRET_KEY is not set. Copy .env.example to .env and set a long '
                'random value (python -c "import secrets; print(secrets.token_hex(32))").'
            )

    from . import db, security
    db.init_app(app)
    security.init_app(app)

    def static_url(filename):
        path = Path(app.static_folder) / filename
        version = int(path.stat().st_mtime) if path.is_file() else 0
        return url_for('static', filename=filename, v=version)

    app.jinja_env.globals['static_url'] = static_url
    app.jinja_env.globals['demo_mode'] = app.config['DEMO_MODE']

    from .blueprints import admin, auth, customer, employee
    for module in (auth, customer, employee, admin):
        app.register_blueprint(module.bp)

    with app.app_context():
        db.init_db()
        if app.config['DEMO_MODE']:
            from .demo import seed_demo_data
            seed_demo_data(db.get_db())

    return app
