from cryptobank import db as database
from tests.conftest import wallet_of


def authed_post(client, url, **data):
    with client.session_transaction() as session:
        token = session['csrf_token']
    return client.post(url, data={**data, 'csrf_token': token})


def deposit_rows(app):
    with app.app_context():
        return database.get_db().execute('SELECT * FROM money_requests ORDER BY id').fetchall()


def test_deposit_request_does_not_change_balance_until_approved(app, login_as):
    customer = login_as('alice')
    authed_post(customer, '/customer/request_deposit', amount='25.00')
    rows = deposit_rows(app)
    assert len(rows) == 1 and rows[0]['status'] == 'pending' and rows[0]['amount_cents'] == 2_500
    assert wallet_of(app, 'alice')['balance_cents'] == 0


def test_invalid_deposit_amount_creates_no_request(app, login_as):
    authed_post(login_as('alice'), '/customer/request_deposit', amount='-5')
    assert deposit_rows(app) == []


def test_customer_cannot_create_more_than_three_pending_deposit_requests(app, login_as):
    client = login_as('alice')
    for _ in range(4):
        authed_post(client, '/customer/request_deposit', amount='10.00')
    with app.app_context():
        count = database.get_db().execute(
            "SELECT COUNT(*) FROM money_requests WHERE user_id = 1 AND status = 'pending'"
        ).fetchone()[0]
    assert count == 3


def test_approval_credits_wallet_logs_action_and_adds_block(app, login_as):
    authed_post(login_as('alice'), '/customer/request_deposit', amount='25.00')
    employee = login_as('staff')
    assert authed_post(employee, '/employee/handle_request/1', action='approve').status_code == 302
    assert wallet_of(app, 'alice')['balance_cents'] == 2_500
    with app.app_context():
        db = database.get_db()
        assert db.execute('SELECT status, handled_by FROM money_requests').fetchone()['status'] == 'approved'
        assert db.execute("SELECT COUNT(*) FROM transactions WHERE type = 'deposit'").fetchone()[0] == 1
        assert db.execute('SELECT COUNT(*) FROM blocks').fetchone()[0] == 1
        assert 'approved request 1' in db.execute('SELECT action FROM employee_actions').fetchone()['action']


def test_request_cannot_be_approved_twice(app, login_as):
    authed_post(login_as('alice'), '/customer/request_deposit', amount='25.00')
    employee = login_as('staff')
    authed_post(employee, '/employee/handle_request/1', action='approve')
    authed_post(employee, '/employee/handle_request/1', action='approve')
    assert wallet_of(app, 'alice')['balance_cents'] == 2_500


def test_rejection_leaves_balance_unchanged_and_blocks_later_approval(app, login_as):
    authed_post(login_as('alice'), '/customer/request_deposit', amount='25.00')
    employee = login_as('staff')
    authed_post(employee, '/employee/handle_request/1', action='reject')
    authed_post(employee, '/employee/handle_request/1', action='approve')
    assert wallet_of(app, 'alice')['balance_cents'] == 0
    assert deposit_rows(app)[0]['status'] == 'rejected'


def test_unknown_action_and_missing_request_are_harmless(app, login_as):
    authed_post(login_as('alice'), '/customer/request_deposit', amount='25.00')
    employee = login_as('staff')
    assert authed_post(employee, '/employee/handle_request/1', action='explode').status_code == 302
    assert authed_post(employee, '/employee/handle_request/999', action='approve').status_code == 302
    assert deposit_rows(app)[0]['status'] == 'pending'
