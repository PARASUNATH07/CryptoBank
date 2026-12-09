from concurrent.futures import ThreadPoolExecutor

import pytest

from cryptobank import db as database
from cryptobank import ledger
from tests.conftest import fund, wallet_of


def balances(app):
    with app.app_context():
        rows = database.get_db().execute('SELECT w.wallet_id, w.balance_cents, u.username FROM wallets w '
                                         'JOIN users u ON u.id = w.user_id').fetchall()
    return {row['username']: row['balance_cents'] for row in rows}


def counts(app):
    with app.app_context():
        db = database.get_db()
        return (db.execute('SELECT COUNT(*) FROM transactions').fetchone()[0],
                db.execute('SELECT COUNT(*) FROM blocks').fetchone()[0])


def send(client, receiver, amount):
    client.get('/customer/dashboard')
    with client.session_transaction() as session:
        token = session['csrf_token']
        transfer_token = session['transfer_token']
    return client.post(
        '/customer/transfer',
        data={'receiver_wallet': receiver, 'amount': amount, 'csrf_token': token, 'transfer_token': transfer_token},
    )


def test_transfer_moves_exact_cents_and_records_transaction_and_block(app, login_as):
    fund(app, 'alice', 10_000)
    client = login_as('alice')
    before = counts(app)
    response = send(client, wallet_of(app, 'bob')['wallet_id'].lower(), '12.50')  # case-insensitive wallet id
    assert response.status_code == 302
    assert balances(app)['alice'] == 8_750 and balances(app)['bob'] == 1_250
    assert counts(app) == (before[0] + 1, before[1] + 1)


def test_transfer_conserves_total_money(app, login_as):
    fund(app, 'alice', 10_000)
    client = login_as('alice')
    total = sum(balances(app).values())
    for amount in ('0.10', '0.20', '33.33', '1'):
        send(client, wallet_of(app, 'bob')['wallet_id'], amount)
    assert sum(balances(app).values()) == total


def test_transfer_form_token_prevents_double_submission(app, login_as):
    fund(app, 'alice', 1_000)
    client = login_as('alice')
    client.get('/customer/dashboard')
    with client.session_transaction() as session:
        csrf_token = session['csrf_token']
        transfer_token = session['transfer_token']
    data = {
        'receiver_wallet': wallet_of(app, 'bob')['wallet_id'],
        'amount': '1.00',
        'csrf_token': csrf_token,
        'transfer_token': transfer_token,
    }
    client.post('/customer/transfer', data=data)
    client.post('/customer/transfer', data=data)
    assert balances(app)['alice'] == 900 and balances(app)['bob'] == 100


def test_concurrent_transfers_never_overdraw_or_create_money(app):
    fund(app, 'alice', 1_000)
    with app.app_context():
        sender_id = database.get_user_by_username('alice')['id']
    receiver_wallet = wallet_of(app, 'bob')['wallet_id']

    def send_one(_number):
        with app.app_context():
            try:
                ledger.transfer(database.get_db(), sender_id, receiver_wallet, 100)
            except ledger.BankError:
                return False
            return True

    with ThreadPoolExecutor(max_workers=20) as executor:
        succeeded = list(executor.map(send_one, range(20)))

    assert sum(succeeded) == 10
    assert balances(app)['alice'] == 0 and balances(app)['bob'] == 1_000
    assert sum(balances(app).values()) == 1_000


@pytest.mark.parametrize('amount', ['', '0', '-1', '1e3', 'NaN', '0.001', 'abc'])
def test_invalid_amounts_change_nothing(app, login_as, amount):
    fund(app, 'alice', 10_000)
    client = login_as('alice')
    before_balances, before_counts = balances(app), counts(app)
    send(client, wallet_of(app, 'bob')['wallet_id'], amount)
    assert balances(app) == before_balances and counts(app) == before_counts


def test_insufficient_balance_is_refused_and_rolled_back(app, login_as):
    fund(app, 'alice', 500)
    client = login_as('alice')
    before_balances, before_counts = balances(app), counts(app)
    send(client, wallet_of(app, 'bob')['wallet_id'], '5.01')
    assert balances(app) == before_balances and counts(app) == before_counts


def test_transfer_of_entire_balance_is_allowed(app, login_as):
    fund(app, 'alice', 500)
    send(login_as('alice'), wallet_of(app, 'bob')['wallet_id'], '5.00')
    assert balances(app)['alice'] == 0 and balances(app)['bob'] == 500


def test_self_transfer_is_rejected(app, login_as):
    fund(app, 'alice', 10_000)
    before = balances(app), counts(app)
    send(login_as('alice'), wallet_of(app, 'alice')['wallet_id'], '10.00')
    assert (balances(app), counts(app)) == before


def test_unknown_receiver_is_rejected(app, login_as):
    fund(app, 'alice', 10_000)
    before = balances(app), counts(app)
    send(login_as('alice'), 'WNOSUCHWALLET', '10.00')
    assert (balances(app), counts(app)) == before


def test_failure_inside_transaction_rolls_back_everything(app, monkeypatch):
    """If recording the ledger block fails, the balance changes must not persist."""
    from cryptobank import ledger
    fund(app, 'alice', 10_000)

    def boom(*_args, **_kwargs):
        raise RuntimeError('simulated crash')

    monkeypatch.setattr(ledger, 'record_transaction', boom)
    with app.app_context(), pytest.raises(RuntimeError):
        ledger.transfer(database.get_db(), database.get_user_by_username('alice')['id'],
                        wallet_of(app, 'bob')['wallet_id'], 1_000)
    assert balances(app)['alice'] == 10_000 and balances(app)['bob'] == 0
