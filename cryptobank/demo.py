"""Fake demo data, used by ``seed_demo.py`` and by the optional ``CRYPTO_BANK_DEMO=1`` start-up seeding.

Demo passwords are public: only ever use this on a throw-away database.
"""

from . import db as database
from . import ledger

DEMO_PASSWORD = 'demo-password-123'  # noqa: S105 - intentionally public demo credential
DEMO_USERS = ('demo_admin', 'demo_employee', 'alice', 'bob', 'carol')


def seed_demo_data(db):
    """Populate an empty database. Returns ``False`` (and does nothing) if users already exist."""
    if db.execute('SELECT COUNT(*) FROM users').fetchone()[0]:
        return False

    admin_id = database.create_user('demo_admin', DEMO_PASSWORD, role='employee', is_admin=True)
    database.create_user('demo_employee', DEMO_PASSWORD, role='employee')
    customer_ids = {name: database.create_user(name, DEMO_PASSWORD) for name in ('alice', 'bob', 'carol')}

    for name, cents in (('alice', 50_000), ('bob', 20_000), ('carol', 7_550)):
        ledger.create_deposit_request(db, customer_ids[name], cents)
    for request_id in (1, 2, 3):
        ledger.approve_deposit(db, request_id, admin_id)
    ledger.create_deposit_request(db, customer_ids['bob'], 12_500)  # left pending for the demo

    def wallet(name):
        return database.get_wallet_by_user(customer_ids[name])['wallet_id']

    ledger.transfer(db, customer_ids['alice'], wallet('bob'), 12_550)
    ledger.transfer(db, customer_ids['bob'], wallet('carol'), 3_000)
    return True
