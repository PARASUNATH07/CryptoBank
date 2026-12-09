from cryptobank import db as database
from tests.conftest import login


def _lock(app, username):
    with app.app_context():
        database.get_db().execute(
            'UPDATE users SET failed_login_count = 3, locked_until = ? WHERE username = ?',
            ('2999-01-01T00:00:00+00:00', username),
        )
        return database.get_user_by_username(username)['id']


def test_admin_users_page_lists_accounts_and_lock_state(app, login_as):
    _lock(app, 'alice')
    page = login_as('boss').get('/admin/users').get_data(as_text=True)
    assert 'alice' in page and 'bob' in page and 'Locked until' in page


def test_admin_can_unlock_user_and_action_is_audited(app, login_as):
    user_id = _lock(app, 'alice')
    admin = login_as('boss')
    with admin.session_transaction() as session:
        token = session['csrf_token']
    assert admin.post(f'/admin/users/{user_id}/unlock', data={'csrf_token': token}).status_code == 302
    with app.app_context():
        user = database.get_user(user_id)
        assert user['locked_until'] is None and user['failed_login_count'] == 0
    assert 'unlocked user alice' in admin.get('/admin/audit').get_data(as_text=True)
    assert login(app.test_client(), 'alice').headers['Location'].endswith('/dashboard')


def test_unlock_unknown_user_is_handled(app, login_as):
    admin = login_as('boss')
    with admin.session_transaction() as session:
        token = session['csrf_token']
    assert admin.post('/admin/users/9999/unlock', data={'csrf_token': token}).status_code == 302


def test_user_management_is_admin_only(app, login_as, client):
    assert client.get('/admin/users').status_code == 302
    assert login_as('alice').get('/admin/users').status_code == 403
    assert login_as('staff').get('/admin/users').status_code == 403
    staff = login_as('staff')
    with staff.session_transaction() as session:
        token = session['csrf_token']
    assert staff.post('/admin/users/1/unlock', data={'csrf_token': token}).status_code == 403
