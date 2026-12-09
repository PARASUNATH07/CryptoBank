"""WSGI entry point, e.g. ``gunicorn wsgi:app``."""

from cryptobank import create_app

app = create_app()
