from cryptobank import db as database
from tests.conftest import fund


def test_create_admin_command(app, monkeypatch):
    runner = app.test_cli_runner()
    monkeypatch.setattr('cryptobank.cli.getpass', lambda _prompt: 'long-password')
    result = runner.invoke(args=['create-admin', '--username', 'newadmin'])
    assert result.exit_code == 0, result.output
    with app.app_context():
        user = database.get_user_by_username('newadmin')
        assert user['role'] == 'employee' and user['is_admin'] == 1


def test_create_admin_rejects_duplicates_and_bad_input(app, monkeypatch):
    monkeypatch.setattr('cryptobank.cli.getpass', lambda _prompt: 'long-password')
    runner = app.test_cli_runner()
    assert runner.invoke(args=['create-admin', '--username', 'boss']).exit_code != 0
    assert runner.invoke(args=['create-admin', '--username', 'x']).exit_code != 0
    monkeypatch.setattr('cryptobank.cli.getpass', lambda _prompt: 'short')
    assert runner.invoke(args=['create-admin', '--username', 'valid_name']).exit_code != 0


def test_verify_chain_command_reports_ok_and_failure(app):
    fund(app, 'alice', 1_000)
    runner = app.test_cli_runner()
    ok = runner.invoke(args=['verify-chain'])
    assert ok.exit_code == 0 and 'OK' in ok.output
    with app.app_context():
        database.get_db().execute('UPDATE wallets SET balance_cents = balance_cents + 1 WHERE user_id = 1')
    failed = runner.invoke(args=['verify-chain'])
    assert failed.exit_code == 1 and 'FAILED' in failed.output


def test_init_db_command_is_idempotent(app):
    assert app.test_cli_runner().invoke(args=['init-db']).exit_code == 0


def test_unlock_user_command_clears_a_lockout(app):
    with app.app_context():
        database.get_db().execute(
            'UPDATE users SET failed_login_count = 3, locked_until = ? WHERE username = ?',
            ('2999-01-01T00:00:00+00:00', 'alice'),
        )
    runner = app.test_cli_runner()
    result = runner.invoke(args=['unlock-user', 'alice'])
    assert result.exit_code == 0 and 'unlocked' in result.output
    with app.app_context():
        user = database.get_user_by_username('alice')
        assert user['locked_until'] is None and user['failed_login_count'] == 0


def test_unlock_user_command_reports_unknown_users(app):
    result = app.test_cli_runner().invoke(args=['unlock-user', 'ghost'])
    assert result.exit_code != 0 and 'not found' in result.output
