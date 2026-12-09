"""Populate an EMPTY database with fake demo data: ``python seed_demo.py``.

Creates one admin, one employee and three customers with a few approved deposits and
transfers, so the app can be explored immediately. Demo passwords are public: never use
this on anything but a throw-away local database.
"""

from run import ensure_env_file


def main():
    ensure_env_file()
    from cryptobank import create_app
    from cryptobank import db as database
    from cryptobank.demo import DEMO_PASSWORD, seed_demo_data

    app = create_app()
    with app.app_context():
        if not seed_demo_data(database.get_db()):
            raise SystemExit('Database already has users; refusing to seed. Delete database.db to start fresh.')

    print('Demo data created. Log in as demo_admin, demo_employee, alice, bob or carol.')
    print(f'Password for all demo users: {DEMO_PASSWORD}')


if __name__ == '__main__':
    main()
