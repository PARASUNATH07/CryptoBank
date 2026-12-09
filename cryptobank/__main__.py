"""Run CryptoBank with ``python -m cryptobank`` or the ``cryptobank`` command."""

from . import create_app


def main():
    create_app().run(host='127.0.0.1', port=5000)


if __name__ == '__main__':
    main()
