"""Local development launcher: ``python run.py``.

On first run it creates a ``.env`` file with a freshly generated secret key if none exists.
"""

import os
import secrets
from pathlib import Path

ENV_FILE = Path(__file__).resolve().parent / '.env'


def ensure_env_file():
    if os.environ.get('CRYPTO_BANK_SECRET_KEY') or ENV_FILE.exists():
        return
    ENV_FILE.write_text(f'CRYPTO_BANK_SECRET_KEY={secrets.token_hex(32)}\n', encoding='utf-8')
    print(f'Created {ENV_FILE.name} with a new random secret key.')


if __name__ == '__main__':
    ensure_env_file()
    from cryptobank import create_app

    create_app().run(host='127.0.0.1', port=5000, debug=os.environ.get('FLASK_DEBUG') == '1')
