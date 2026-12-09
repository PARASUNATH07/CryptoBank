import pytest

from cryptobank import db as database
from cryptobank import ledger
from tests.conftest import fund, wallet_of


def make_history(app):
    fund(app, 'alice', 10_000)
    fund(app, 'bob', 5_000)
    with app.app_context():
        db = database.get_db()
        ledger.transfer(db, database.get_user_by_username('alice')['id'], wallet_of(app, 'bob')['wallet_id'], 1_234)


def status(app):
    with app.app_context():
        return ledger.verify_chain(database.get_db())


def execute(app, sql, params=()):
    with app.app_context():
        database.get_db().execute(sql, params)


def test_empty_chain_is_valid(app):
    result = status(app)
    assert result.ok and result.blocks_checked == 0


def test_untouched_chain_is_valid_and_blocks_are_linked(app):
    make_history(app)
    result = status(app)
    assert result.ok and result.blocks_checked == 3
    with app.app_context():
        blocks = database.get_db().execute('SELECT * FROM blocks ORDER BY id').fetchall()
    assert blocks[0]['prev_hash'] == ledger.GENESIS_HASH
    assert blocks[1]['prev_hash'] == blocks[0]['hash'] and blocks[2]['prev_hash'] == blocks[1]['hash']


@pytest.mark.parametrize(
    'sql',
    [
        'UPDATE transactions SET amount_cents = 999999 WHERE id = 1',
        "UPDATE blocks SET hash = 'deadbeef' WHERE id = 2",
        'DELETE FROM transactions WHERE id = 1',
        'DELETE FROM blocks WHERE id = 2',
    ],
)
def test_raw_sql_cannot_tamper_with_immutable_ledger_records(app, sql):
    make_history(app)
    with pytest.raises(Exception, match='immutable'):
        execute(app, sql)


def test_balance_reconciliation_detects_wallet_tampering(app):
    make_history(app)
    execute(app, 'UPDATE wallets SET balance_cents = balance_cents + 1 WHERE user_id = 1')
    result = status(app)
    assert not result.ok and 'balances do not match' in result.message


def test_ledger_page_shows_integrity_result(app, login_as):
    make_history(app)
    page = login_as('staff').get('/employee/blocks').get_data(as_text=True)
    assert 'Integrity check passed' in page


def test_record_transaction_requires_a_transaction(app):
    import pytest
    with app.app_context(), pytest.raises(RuntimeError):
        ledger.record_transaction(database.get_db(), 'deposit', None, 'W1', 100)


# ---- Tamper detection by an attacker who has database write access and removes the triggers first.
# The README/architecture notes promise that verify_chain() still catches this; these tests prove it.

TRIGGERS = ('prevent_transaction_update', 'prevent_transaction_delete', 'prevent_block_update', 'prevent_block_delete')


def drop_triggers(app):
    for name in TRIGGERS:
        execute(app, f'DROP TRIGGER {name}')


def tampered_status(app, sql, params=()):
    make_history(app)  # blocks 1-3: deposit, deposit, transfer
    drop_triggers(app)
    execute(app, sql, params)
    return status(app)


def test_edited_transaction_is_detected_and_located(app):
    result = tampered_status(app, 'UPDATE transactions SET amount_cents = 999999 WHERE id = 2')
    assert not result.ok and result.bad_block_id == 2
    assert 'does not match its transaction record' in result.message


def test_edited_block_contents_are_detected(app):
    result = tampered_status(app, "UPDATE blocks SET data = REPLACE(data, '10000', '90000') WHERE id = 1")
    assert not result.ok and result.bad_block_id == 1
    assert 'hash does not match its contents' in result.message


def test_deleted_block_breaks_the_link_to_the_next_one(app):
    result = tampered_status(app, 'DELETE FROM blocks WHERE id = 2')
    assert not result.ok and result.bad_block_id == 3
    assert 'link to the previous block is broken' in result.message


def test_deleted_transaction_is_detected(app):
    result = tampered_status(app, 'DELETE FROM transactions WHERE id = 2')
    assert not result.ok and result.bad_block_id == 2


def test_transactions_without_a_block_are_detected(app):
    result = tampered_status(app, 'DELETE FROM blocks WHERE id = 3')
    assert not result.ok and 'no ledger block' in result.message


def test_reordered_blocks_are_detected(app):
    # Swap the stored contents of blocks 1 and 2 (their ids/hashes stay in place).
    make_history(app)
    drop_triggers(app)
    with app.app_context():
        db = database.get_db()
        first, second = (db.execute('SELECT * FROM blocks WHERE id = ?', (i,)).fetchone() for i in (1, 2))
        for target, source in ((1, second), (2, first)):
            db.execute(
                'UPDATE blocks SET data = ?, hash = ?, timestamp = ? WHERE id = ?',
                (source['data'], source['hash'], source['timestamp'], target),
            )
    assert not status(app).ok


def test_block_with_invalid_json_is_detected_even_with_a_recomputed_hash(app):
    make_history(app)
    drop_triggers(app)
    with app.app_context():
        db = database.get_db()
        block = db.execute('SELECT * FROM blocks WHERE id = 2').fetchone()
        forged = ledger._block_hash(block['prev_hash'], 'not-json', block['timestamp'])
        db.execute('UPDATE blocks SET data = ?, hash = ? WHERE id = 2', ('not-json', forged))
    result = status(app)
    assert not result.ok and result.bad_block_id == 2 and 'not valid JSON' in result.message


def test_idempotency_key_makes_a_repeated_transfer_a_no_op(app):
    fund(app, 'alice', 5_000)
    receiver = wallet_of(app, 'bob')['wallet_id']
    with app.app_context():
        db = database.get_db()
        sender = database.get_user_by_username('alice')['id']
        ledger.transfer(db, sender, receiver, 1_000, idempotency_key='k1')
        with pytest.raises(ledger.BankError, match='already submitted'):
            ledger.transfer(db, sender, receiver, 1_000, idempotency_key='k1')
    assert wallet_of(app, 'bob')['balance_cents'] == 1_000
