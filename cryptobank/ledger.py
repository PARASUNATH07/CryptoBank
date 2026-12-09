"""Business logic for balances and the hash-linked transaction ledger.

Every completed transaction appends a block whose hash covers the previous block's hash,
so :func:`verify_chain` can detect edits made to blocks or to the transactions table.
This is tamper-*evident*, not tamper-proof: someone with full database write access could
rebuild every hash. Real systems add distributed consensus or external anchoring.
"""

import hashlib
import json
import sqlite3
from dataclasses import dataclass

from flask import has_request_context, request

from .db import transaction, utcnow

GENESIS_HASH = '0' * 64


class BankError(Exception):
    """A business-rule failure whose message is safe to show to the user."""


@dataclass(frozen=True)
class ChainStatus:
    ok: bool
    blocks_checked: int
    message: str
    bad_block_id: int | None = None


def _block_hash(prev_hash, data, timestamp):
    return hashlib.sha256(f'{prev_hash}|{data}|{timestamp}'.encode()).hexdigest()


def _payload(tx_id, tx_type, sender, receiver, amount_cents, timestamp):
    return {
        'tx_id': tx_id,
        'type': tx_type,
        'sender': sender,
        'receiver': receiver,
        'amount_cents': amount_cents,
        'timestamp': timestamp,
    }


def _payload_from_row(row):
    return _payload(
        row['id'], row['type'], row['sender_wallet'], row['receiver_wallet'],
        row['amount_cents'], row['timestamp'],
    )


def record_transaction(db, tx_type, sender_wallet, receiver_wallet, amount_cents, meta=None):
    """Insert a completed transaction and append its ledger block.

    Must be called inside :func:`cryptobank.db.transaction` so both rows commit together.
    """
    if not db.in_transaction:
        raise RuntimeError('record_transaction must run inside a database transaction')
    now = utcnow()
    cursor = db.execute(
        'INSERT INTO transactions (type, sender_wallet, receiver_wallet, amount_cents, status, timestamp, meta) '
        "VALUES (?, ?, ?, ?, 'completed', ?, ?)",
        (tx_type, sender_wallet, receiver_wallet, amount_cents, now, json.dumps(meta) if meta else None),
    )
    tx_id = cursor.lastrowid
    last = db.execute('SELECT hash FROM blocks ORDER BY id DESC LIMIT 1').fetchone()
    prev_hash = last['hash'] if last else GENESIS_HASH
    data = json.dumps(
        _payload(tx_id, tx_type, sender_wallet, receiver_wallet, amount_cents, now),
        sort_keys=True, separators=(',', ':'),
    )
    db.execute(
        'INSERT INTO blocks (prev_hash, hash, data, timestamp) VALUES (?, ?, ?, ?)',
        (prev_hash, _block_hash(prev_hash, data, now), data, now),
    )
    return tx_id


def log_action(db, employee_id, action):
    ip_address = request.remote_addr if has_request_context() else None
    user_agent = request.user_agent.string[:512] if has_request_context() else None
    db.execute(
        'INSERT INTO employee_actions (employee_id, action, timestamp, ip_address, user_agent) VALUES (?, ?, ?, ?, ?)',
        (employee_id, action, utcnow(), ip_address, user_agent),
    )


def transfer(db, sender_user_id, receiver_wallet_id, amount_cents, idempotency_key=None):
    """Move funds between two wallets atomically. Raises :class:`BankError` on failure."""
    with transaction(db):
        if idempotency_key:
            try:
                db.execute(
                    'INSERT INTO idempotency_keys (user_id, key, created_at) VALUES (?, ?, ?)',
                    (sender_user_id, idempotency_key, utcnow()),
                )
            except sqlite3.IntegrityError as error:
                if 'UNIQUE constraint failed' in str(error):
                    raise BankError('This transfer was already submitted') from error
                raise
        sender = db.execute('SELECT * FROM wallets WHERE user_id = ?', (sender_user_id,)).fetchone()
        if sender is None:
            raise BankError('Wallet not found')
        receiver = db.execute('SELECT * FROM wallets WHERE wallet_id = ?', (receiver_wallet_id,)).fetchone()
        if receiver is None:
            raise BankError('Receiver wallet not found')
        if receiver['id'] == sender['id']:
            raise BankError('You cannot transfer funds to the same wallet')
        debit = db.execute(
            'UPDATE wallets SET balance_cents = balance_cents - ? WHERE id = ? AND balance_cents >= ?',
            (amount_cents, sender['id'], amount_cents),
        )
        if debit.rowcount != 1:
            raise BankError('Insufficient balance')
        db.execute('UPDATE wallets SET balance_cents = balance_cents + ? WHERE id = ?', (amount_cents, receiver['id']))
        return record_transaction(
            db, 'transfer', sender['wallet_id'], receiver['wallet_id'], amount_cents,
            meta={'by_user': sender_user_id},
        )


def create_deposit_request(db, user_id, amount_cents):
    with transaction(db):
        pending = db.execute(
            "SELECT COUNT(*) FROM money_requests WHERE user_id = ? AND status = 'pending'", (user_id,)
        ).fetchone()[0]
        if pending >= 3:
            raise BankError('You already have the maximum number of pending deposit requests')
        db.execute(
            "INSERT INTO money_requests (user_id, amount_cents, status, timestamp) VALUES (?, ?, 'pending', ?)",
            (user_id, amount_cents, utcnow()),
        )


def approve_deposit(db, request_id, employee_id):
    """Approve a pending deposit request and credit the wallet, atomically."""
    with transaction(db):
        req = db.execute(
            "SELECT * FROM money_requests WHERE id = ? AND status = 'pending'", (request_id,)
        ).fetchone()
        if req is None:
            raise BankError('Request not found or already handled')
        wallet = db.execute('SELECT * FROM wallets WHERE user_id = ?', (req['user_id'],)).fetchone()
        if wallet is None:
            raise BankError('Wallet not found')
        db.execute(
            "UPDATE money_requests SET status = 'approved', handled_by = ? WHERE id = ?", (employee_id, request_id)
        )
        db.execute(
            'UPDATE wallets SET balance_cents = balance_cents + ? WHERE id = ?', (req['amount_cents'], wallet['id'])
        )
        log_action(db, employee_id, f'approved request {request_id}')
        record_transaction(
            db, 'deposit', None, wallet['wallet_id'], req['amount_cents'],
            meta={'request_id': request_id, 'handled_by': employee_id},
        )


def reject_deposit(db, request_id, employee_id):
    with transaction(db):
        result = db.execute(
            "UPDATE money_requests SET status = 'rejected', handled_by = ? WHERE id = ? AND status = 'pending'",
            (employee_id, request_id),
        )
        if result.rowcount != 1:
            raise BankError('Request not found or already handled')
        log_action(db, employee_id, f'rejected request {request_id}')


def verify_chain(db):
    """Recompute every hash and cross-check each block against its transaction row."""
    expected_prev = GENESIS_HASH
    checked = 0
    linked_transactions = 0
    for block in db.execute('SELECT * FROM blocks ORDER BY id ASC').fetchall():
        checked += 1
        block_id = block['id']
        if block['prev_hash'] != expected_prev:
            return ChainStatus(False, checked, f'Block {block_id}: link to the previous block is broken', block_id)
        if _block_hash(block['prev_hash'], block['data'], block['timestamp']) != block['hash']:
            return ChainStatus(False, checked, f'Block {block_id}: hash does not match its contents', block_id)
        try:
            payload = json.loads(block['data'])
        except ValueError:
            return ChainStatus(False, checked, f'Block {block_id}: data is not valid JSON', block_id)
        tx = db.execute('SELECT * FROM transactions WHERE id = ?', (payload.get('tx_id'),)).fetchone()
        if tx is None or _payload_from_row(tx) != payload:
            return ChainStatus(False, checked, f'Block {block_id}: does not match its transaction record', block_id)
        linked_transactions += 1
        expected_prev = block['hash']
    total = db.execute('SELECT COUNT(*) FROM transactions').fetchone()[0]
    if total != linked_transactions:
        return ChainStatus(False, checked, 'Some transactions have no ledger block', None)
    total_balances = db.execute('SELECT COALESCE(SUM(balance_cents), 0) FROM wallets').fetchone()[0]
    total_deposits = db.execute(
        "SELECT COALESCE(SUM(amount_cents), 0) FROM transactions WHERE type = 'deposit' AND status = 'completed'"
    ).fetchone()[0]
    if total_balances != total_deposits:
        return ChainStatus(False, checked, 'Wallet balances do not match completed deposits', None)
    return ChainStatus(True, checked, 'Chain is valid')
