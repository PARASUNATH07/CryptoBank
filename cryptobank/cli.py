"""``flask --app cryptobank <command>`` helpers."""

from getpass import getpass

import click

from . import db as database
from .ledger import verify_chain
from .validation import password_error, valid_username


def register_commands(app):
    @app.cli.command('init-db')
    def init_db_command():
        """Create any missing tables."""
        database.init_db()
        click.echo('Database initialised.')

    @app.cli.command('create-admin')
    @click.option('--username', prompt='Administrator username')
    def create_admin_command(username):
        """Create an administrator (employee) account."""
        username = username.strip()
        if not valid_username(username):
            raise click.ClickException('Username must contain 3-32 letters, numbers, or underscores.')
        password = getpass('Administrator password: ')
        problem = password_error(password)
        if problem:
            raise click.ClickException(problem)
        try:
            database.create_user(username, password, role='employee', is_admin=True)
        except database.UserExists:
            raise click.ClickException(f'User "{username}" already exists.') from None
        click.echo(f'Administrator "{username}" created.')

    @app.cli.command('verify-chain')
    def verify_chain_command():
        """Check the integrity of the transaction ledger."""
        status = verify_chain(database.get_db())
        click.echo(f'{"OK" if status.ok else "FAILED"}: {status.message} ({status.blocks_checked} blocks checked)')
        raise SystemExit(0 if status.ok else 1)

    @app.cli.command('unlock-user')
    @click.argument('username')
    def unlock_user_command(username):
        """Clear a user's temporary login lockout."""
        user = database.get_user_by_username(username.strip())
        if user is None:
            raise click.ClickException('User not found.')
        database.get_db().execute(
            'UPDATE users SET failed_login_count = 0, locked_until = NULL WHERE id = ?', (user['id'],)
        )
        click.echo(f'User "{user["username"]}" is unlocked.')
