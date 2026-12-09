"""SQLite access: connection handling, schema, transactions and user creation."""

import secrets
import sqlite3
from contextlib import contextmanager
from datetime import UTC, datetime

from flask import current_app, g
from werkzeug.security import generate_password_hash

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('customer', 'employee')),
    is_admin INTEGER NOT NULL DEFAULT 0 CHECK (is_admin IN (0, 1)),
    failed_login_count INTEGER NOT NULL DEFAULT 0,
    locked_until TEXT,
    mfa_secret TEXT,
    mfa_enabled INTEGER NOT NULL DEFAULT 0 CHECK (mfa_enabled IN (0, 1)),
    mfa_last_step INTEGER,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS mfa_recovery_codes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    code_hash TEXT NOT NULL,
    used_at TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS idempotency_keys (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    key TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(user_id, key)
);

CREATE TABLE IF NOT EXISTS wallets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL UNIQUE REFERENCES users(id),
    wallet_id TEXT NOT NULL UNIQUE,
    balance_cents INTEGER NOT NULL DEFAULT 0 CHECK (balance_cents >= 0)
);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    type TEXT NOT NULL,
    sender_wallet TEXT,
    receiver_wallet TEXT NOT NULL,
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    status TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    meta TEXT
);

CREATE TABLE IF NOT EXISTS money_requests (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id INTEGER NOT NULL REFERENCES users(id),
    amount_cents INTEGER NOT NULL CHECK (amount_cents > 0),
    status TEXT NOT NULL CHECK (status IN ('pending', 'approved', 'rejected')),
    timestamp TEXT NOT NULL,
    handled_by INTEGER REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS employee_actions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    employee_id INTEGER NOT NULL REFERENCES users(id),
    action TEXT NOT NULL,
    timestamp TEXT NOT NULL,
    ip_address TEXT,
    user_agent TEXT
);

CREATE TABLE IF NOT EXISTS blocks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    prev_hash TEXT NOT NULL,
    hash TEXT NOT NULL,
    data TEXT NOT NULL,
    timestamp TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_transactions_sender ON transactions(sender_wallet);
CREATE INDEX IF NOT EXISTS idx_transactions_receiver ON transactions(receiver_wallet);
CREATE INDEX IF NOT EXISTS idx_money_requests_status ON money_requests(status);
CREATE INDEX IF NOT EXISTS idx_mfa_recovery_codes_user ON mfa_recovery_codes(user_id);

CREATE TRIGGER IF NOT EXISTS prevent_transaction_update
BEFORE UPDATE ON transactions
BEGIN
    SELECT RAISE(ABORT, 'completed transactions are immutable');
END;

CREATE TRIGGER IF NOT EXISTS prevent_transaction_delete
BEFORE DELETE ON transactions
BEGIN
    SELECT RAISE(ABORT, 'completed transactions are immutable');
END;

CREATE TRIGGER IF NOT EXISTS prevent_block_update
BEFORE UPDATE ON blocks
BEGIN
    SELECT RAISE(ABORT, 'ledger blocks are immutable');
END;

CREATE TRIGGER IF NOT EXISTS prevent_block_delete
BEFORE DELETE ON blocks
BEGIN
    SELECT RAISE(ABORT, 'ledger blocks are immutable');
END;
"""


class UserExists(Exception):
    """Raised when a username is already taken."""


def utcnow():
    return datetime.now(UTC).isoformat(timespec='seconds')


def get_db():
    """Return the SQLite connection for the current request/app context.

    The connection runs in autocommit mode; use :func:`transaction` for atomic writes.
    """
    if 'db' not in g:
        connection = sqlite3.connect(current_app.config['DATABASE'], timeout=10, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys = ON')
        g.db = connection
    return g.db


def close_db(_exception=None):
    connection = g.pop('db', None)
    if connection is not None:
        connection.close()


@contextmanager
def transaction(db):
    """Run a block inside ``BEGIN IMMEDIATE`` ... ``COMMIT``; roll back on any exception."""
    db.execute('BEGIN IMMEDIATE')
    try:
        yield db
    except BaseException:
        db.execute('ROLLBACK')
        raise
    else:
        db.execute('COMMIT')


def fetch_page(db, sql, params, page):
    """Fetch one page of ``sql`` (a trusted constant query). Returns ``(rows, has_next)``."""
    per_page = current_app.config['PAGE_SIZE']
    page = max(1, min(page, 1_000_000))
    rows = db.execute(f'{sql} LIMIT ? OFFSET ?', (*params, per_page + 1, (page - 1) * per_page)).fetchall()
    return rows[:per_page], len(rows) > per_page


def init_db():
    db = get_db()
    db.executescript(SCHEMA)
    db.execute('CREATE TABLE IF NOT EXISTS schema_migrations (version INTEGER PRIMARY KEY, applied_at TEXT NOT NULL)')
    _apply_migration(db, 1, 'users', 'failed_login_count', 'INTEGER NOT NULL DEFAULT 0')
    _apply_migration(db, 2, 'users', 'locked_until', 'TEXT')
    _apply_migration(db, 3, 'users', 'mfa_secret', 'TEXT')
    _apply_migration(db, 4, 'users', 'mfa_enabled', 'INTEGER NOT NULL DEFAULT 0')
    _apply_migration(db, 5, 'employee_actions', 'ip_address', 'TEXT')
    _apply_migration(db, 6, 'employee_actions', 'user_agent', 'TEXT')
    _apply_migration(db, 7, 'users', 'mfa_last_step', 'INTEGER')


def _apply_migration(db, version, table, column, definition):
    """Apply one additive SQLite migration once; safe for existing local databases."""
    if db.execute('SELECT 1 FROM schema_migrations WHERE version = ?', (version,)).fetchone():
        return
    columns = {row['name'] for row in db.execute(f'PRAGMA table_info({table})')}
    if column not in columns:
        db.execute(f'ALTER TABLE {table} ADD COLUMN {column} {definition}')
    db.execute('INSERT INTO schema_migrations (version, applied_at) VALUES (?, ?)', (version, utcnow()))


def new_wallet_id():
    return 'W' + secrets.token_hex(6).upper()


def get_user_by_username(username):
    return get_db().execute('SELECT * FROM users WHERE username = ?', (username,)).fetchone()


def get_user(user_id):
    return get_db().execute('SELECT * FROM users WHERE id = ?', (user_id,)).fetchone()


def get_wallet_by_user(user_id):
    return get_db().execute('SELECT * FROM wallets WHERE user_id = ?', (user_id,)).fetchone()


def create_user(username, password, role='customer', is_admin=False, db=None):
    """Create a user (plus a wallet for customers). Returns the new user id."""
    db = db or get_db()
    password_hash = generate_password_hash(password, method=current_app.config['PASSWORD_HASH_METHOD'])

    def insert_user():
        cursor = db.execute(
            'INSERT INTO users (username, password_hash, role, is_admin, created_at) VALUES (?, ?, ?, ?, ?)',
            (username, password_hash, role, int(is_admin), utcnow()),
        )
        user_id = cursor.lastrowid
        if role == 'customer':
            db.execute(
                'INSERT INTO wallets (user_id, wallet_id, balance_cents) VALUES (?, ?, 0)',
                (user_id, new_wallet_id()),
            )
        return user_id

    try:
        if db.in_transaction:
            return insert_user()
        with transaction(db):
            return insert_user()
    except sqlite3.IntegrityError as error:
        raise UserExists(username) from error


def init_app(app):
    app.teardown_appcontext(close_db)

    from .cli import register_commands
    register_commands(app)
