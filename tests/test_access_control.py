"""Role-based access matrix: who may open which page."""

import pytest

CUSTOMER_PAGES = ['/customer/dashboard', '/customer/transactions']
EMPLOYEE_PAGES = ['/employee/dashboard', '/employee/requests', '/employee/transactions', '/employee/customers',
                  '/employee/blocks', '/employee/export_transactions']
ADMIN_PAGES = ['/admin/reports', '/admin/audit']
ALL_PAGES = CUSTOMER_PAGES + EMPLOYEE_PAGES + ADMIN_PAGES


@pytest.mark.parametrize('url', ALL_PAGES)
def test_anonymous_users_are_sent_to_login(client, url):
    response = client.get(url)
    assert response.status_code == 302 and '/login' in response.headers['Location']


@pytest.mark.parametrize('url', EMPLOYEE_PAGES + ADMIN_PAGES)
def test_customers_cannot_open_staff_pages(login_as, url):
    # Regression: /blocks used to be readable by any logged-in user and leaked every transaction.
    assert login_as('alice').get(url).status_code == 403


@pytest.mark.parametrize('url', CUSTOMER_PAGES + ADMIN_PAGES)
def test_plain_employees_cannot_open_customer_or_admin_pages(login_as, url):
    assert login_as('staff').get(url).status_code == 403


@pytest.mark.parametrize('url', EMPLOYEE_PAGES + ADMIN_PAGES)
def test_admins_can_open_staff_and_admin_pages(login_as, url):
    assert login_as('boss').get(url).status_code == 200


@pytest.mark.parametrize('url', CUSTOMER_PAGES)
def test_customers_can_open_customer_pages(login_as, url):
    assert login_as('alice').get(url).status_code == 200


def test_customer_cannot_post_to_staff_endpoints(login_as):
    client = login_as('alice')
    with client.session_transaction() as session:
        token = session['csrf_token']
    for url, data in (('/employee/handle_request/1', {'action': 'approve'}),
                      ('/admin/add_employee', {'username': 'evil', 'password': 'long-password', 'is_admin': 'on'})):
        assert client.post(url, data={**data, 'csrf_token': token}).status_code == 403


def test_plain_employee_cannot_create_admins(app, login_as):
    client = login_as('staff')
    with client.session_transaction() as session:
        token = session['csrf_token']
    response = client.post('/admin/add_employee', data={
        'username': 'sneaky', 'password': 'long-password', 'is_admin': 'on', 'csrf_token': token})
    assert response.status_code == 403
    from cryptobank import db as database
    with app.app_context():
        assert database.get_user_by_username('sneaky') is None
