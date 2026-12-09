"""Create the first CryptoBank administrator: ``python bootstrap_admin.py``.

Equivalent to ``flask --app cryptobank create-admin``.
"""

from getpass import getpass

from run import ensure_env_file


def main():
    ensure_env_file()
    from cryptobank import create_app
    from cryptobank import db as database
    from cryptobank.validation import password_error, valid_username

    username = input('Administrator username: ').strip()
    password = getpass('Administrator password: ')

    if not valid_username(username):
        raise SystemExit('Username must contain 3-32 letters, numbers, or underscores.')
    problem = password_error(password)
    if problem:
        raise SystemExit(problem)

    app = create_app()
    with app.app_context():
        try:
            database.create_user(username, password, role='employee', is_admin=True)
        except database.UserExists:
            raise SystemExit(f'User "{username}" already exists.') from None
    print(f'Administrator "{username}" created. You can now start the app with: python run.py')


if __name__ == '__main__':
    main()
