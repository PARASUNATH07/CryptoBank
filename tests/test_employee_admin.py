from cryptobank import db as database
from tests.conftest import fund


def authed_post(client, url, **data):
    with client.session_transaction() as session:
        token = session['csrf_token']
    return client.post(url, data={**data, 'csrf_token': token})


def test_admin_can_add_employee_and_action_is_audited(app, login_as):
    admin = login_as('boss')
    assert authed_post(admin, '/admin/add_employee', username='newstaff', password='long-password').status_code == 302
    with app.app_context():
        user = database.get_user_by_username('newstaff')
        assert user['role'] == 'employee' and not user['is_admin']
        assert database.get_wallet_by_user(user['id']) is None  # staff accounts do not get wallets
    assert 'added employee newstaff' in admin.get('/admin/audit').get_data(as_text=True)


def test_admin_can_create_another_admin(app, login_as):
    authed_post(login_as('boss'), '/admin/add_employee', username='boss2', password='long-password', is_admin='on')
    with app.app_context():
        assert database.get_user_by_username('boss2')['is_admin'] == 1


def test_add_employee_validates_input(app, login_as):
    admin = login_as('boss')
    authed_post(admin, '/admin/add_employee', username='x', password='long-password')
    authed_post(admin, '/admin/add_employee', username='validname', password='short')
    authed_post(admin, '/admin/add_employee', username='alice', password='long-password')  # duplicate
    with app.app_context():
        assert database.get_user_by_username('validname') is None


def test_reports_show_totals(app, login_as):
    fund(app, 'alice', 12_345)
    page = login_as('boss').get('/admin/reports').get_data(as_text=True)
    assert '123.45' in page and 'Ledger integrity' in page


def test_customer_list_hides_staff_and_shows_balances(app, login_as):
    fund(app, 'alice', 5_000)
    page = login_as('staff').get('/employee/customers').get_data(as_text=True)
    assert 'alice' in page and '50.00' in page and 'boss' not in page


def test_csv_export_formats_amounts_and_blocks_formula_injection(app, login_as):
    fund(app, 'alice', 1_050)
    with app.app_context():
        db = database.get_db()
        db.execute("INSERT INTO transactions (type, sender_wallet, receiver_wallet, amount_cents, status, timestamp)"
                   " VALUES ('=HYPERLINK(\"http://evil\")', NULL, 'W1', 100, 'completed', 'now')")
    response = login_as('staff').get('/employee/export_transactions')
    assert response.mimetype == 'text/csv'
    assert 'attachment' in response.headers['Content-Disposition']
    body = response.get_data(as_text=True)
    assert ',10.50,' in body
    assert "'=HYPERLINK" in body and '\n2,=HYPERLINK' not in body


def test_transaction_lists_are_paginated(app, login_as):
    with app.app_context():
        db = database.get_db()
        for i in range(12):
            db.execute(
                'INSERT INTO transactions (type, sender_wallet, receiver_wallet, amount_cents, status, timestamp)'
                " VALUES ('deposit', NULL, ?, 100, 'completed', 'now')", (f'WAL{i:02d}',))
    staff = login_as('staff')
    first = staff.get('/employee/transactions').get_data(as_text=True)
    assert 'WAL11' in first and 'WAL06' not in first and 'Older' in first  # PAGE_SIZE is 5 in tests
    third = staff.get('/employee/transactions?page=3').get_data(as_text=True)
    assert 'WAL01' in third and 'WAL00' in third and 'Older' not in third
    assert staff.get('/employee/transactions?page=abc').status_code == 200
    assert staff.get('/employee/transactions?page=-4').status_code == 200


def test_user_content_is_html_escaped(app, login_as):
    """Templates auto-escape; a hostile wallet id must never render as markup."""
    with app.app_context():
        database.get_db().execute(
            "INSERT INTO transactions (type, sender_wallet, receiver_wallet, amount_cents, status, timestamp)"
            " VALUES ('deposit', NULL, '<script>alert(1)</script>', 100, 'completed', 'now')")
    page = login_as('staff').get('/employee/transactions').get_data(as_text=True)
    assert '<script>alert(1)</script>' not in page and '&lt;script&gt;' in page
