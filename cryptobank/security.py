"""Authentication helpers, CSRF protection, login throttling and security headers."""

import hashlib
import secrets
import threading
import time
from functools import wraps

from flask import abort, current_app, flash, g, redirect, render_template, request, session, url_for
from markupsafe import Markup
from werkzeug.security import generate_password_hash

from . import db as database
from .validation import format_cents


class LoginThrottle:
    """Tiny in-memory limiter: lock a (client, username) pair after repeated failures.

    Per-process state; a production deployment would use a shared store such as Redis.
    """

    def __init__(self, max_attempts, lockout_seconds):
        self.max_attempts = max_attempts
        self.lockout_seconds = lockout_seconds
        self._failures = {}
        self._lock = threading.Lock()

    def _expired(self, entry, now):
        return now - entry[1] >= self.lockout_seconds

    def is_locked(self, key):
        with self._lock:
            entry = self._failures.get(key)
            if entry is None:
                return False
            if self._expired(entry, time.monotonic()):
                del self._failures[key]
                return False
            return entry[0] >= self.max_attempts

    def record_failure(self, key):
        now = time.monotonic()
        with self._lock:
            if len(self._failures) > 10_000:
                self._failures = {k: v for k, v in self._failures.items() if not self._expired(v, now)}
            entry = self._failures.get(key)
            count = 0 if entry is None or self._expired(entry, now) else entry[0]
            self._failures[key] = (count + 1, now)

    def reset(self, key):
        with self._lock:
            self._failures.pop(key, None)


_dummy_hash = None


def dummy_password_hash():
    """A throw-away hash so unknown usernames cost the same time as known ones."""
    global _dummy_hash
    if _dummy_hash is None:
        _dummy_hash = generate_password_hash(secrets.token_hex(8), method=current_app.config['PASSWORD_HASH_METHOD'])
    return _dummy_hash


def password_version(user):
    """Short fingerprint of the stored password hash.

    Stored in the session at login; when the password changes, every other session for the
    account stops matching and is signed out.
    """
    return hashlib.sha256(user['password_hash'].encode()).hexdigest()[:16]


# ---------------------------------------------------------------- CSRF

def ensure_csrf_token():
    if 'csrf_token' not in session:
        session['csrf_token'] = secrets.token_urlsafe(32)
    return session['csrf_token']


def csrf_input():
    return Markup('<input type="hidden" name="csrf_token" value="{}">').format(ensure_csrf_token())


def _csrf_valid():
    expected = session.get('csrf_token', '')
    submitted = request.form.get('csrf_token', '')
    return bool(expected) and secrets.compare_digest(expected.encode(), submitted.encode())


# ---------------------------------------------------------------- access control

def home_endpoint(user):
    return 'employee.dashboard' if user['role'] == 'employee' else 'customer.dashboard'


def _require(predicate, message='You do not have access to that page'):
    def decorator(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if g.user is None:
                flash('Please log in to continue', 'warning')
                return redirect(url_for('auth.login'))
            if not predicate(g.user):
                abort(403, message)
            return view(*args, **kwargs)
        return wrapped
    return decorator


login_required = _require(lambda user: True)
customer_required = _require(lambda user: user['role'] == 'customer', 'This page is for customers only')
employee_required = _require(lambda user: user['role'] == 'employee', 'This page is for employees only')
admin_required = _require(
    lambda user: user['role'] == 'employee' and bool(user['is_admin']), 'Administrator access is required'
)


# ---------------------------------------------------------------- app wiring

def init_app(app):
    app.extensions['login_throttle'] = LoginThrottle(
        app.config['LOGIN_MAX_ATTEMPTS'], app.config['LOGIN_LOCKOUT_SECONDS']
    )
    # Second, address-wide limiter: stops one client spraying guesses across many usernames.
    app.extensions['login_ip_throttle'] = LoginThrottle(
        app.config['LOGIN_IP_MAX_ATTEMPTS'], app.config['LOGIN_LOCKOUT_SECONDS']
    )
    app.jinja_env.globals['csrf_input'] = csrf_input
    app.jinja_env.filters['money'] = format_cents
    app.jinja_env.filters['timestamp'] = lambda value: f'{value[:10]} {value[11:19]} UTC' if value else '-'

    @app.before_request
    def load_user_and_check_csrf():
        g.user = None
        if request.endpoint == 'static':
            return None
        user_id = session.get('user_id')
        if user_id is not None:
            g.user = database.get_user(user_id)
            if g.user is None:  # account no longer exists
                session.clear()
            elif session.get('pwv') != password_version(g.user):  # password changed elsewhere
                g.user = None
                session.clear()
        if request.method == 'POST':
            if not _csrf_valid():
                abort(400, 'Invalid or missing CSRF token.')
        else:
            ensure_csrf_token()
        return None

    @app.after_request
    def set_security_headers(response):
        response.headers.setdefault('X-Content-Type-Options', 'nosniff')
        response.headers.setdefault('X-Frame-Options', 'DENY')
        response.headers.setdefault('Referrer-Policy', 'same-origin')
        response.headers.setdefault('Permissions-Policy', 'camera=(), microphone=(), geolocation=(), payment=()')
        response.headers.setdefault('Cross-Origin-Opener-Policy', 'same-origin')
        response.headers.setdefault(
            'Content-Security-Policy',
            "default-src 'self'; img-src 'self' data:; object-src 'none'; "
            "base-uri 'self'; form-action 'self'; frame-ancestors 'none'",
        )
        if app.config['SESSION_COOKIE_SECURE']:
            response.headers.setdefault('Strict-Transport-Security', 'max-age=31536000; includeSubDomains')
        if g.get('user') is not None:
            response.headers['Cache-Control'] = 'no-store, no-cache, must-revalidate, max-age=0'
            response.headers['Pragma'] = 'no-cache'
            response.headers['Expires'] = '0'
        return response

    def render_error(error):
        status = getattr(error, 'code', 500)
        return render_template('error.html', code=status, description=getattr(error, 'description', '')), status

    for code in (400, 403, 404, 405, 413, 429, 500):
        app.register_error_handler(code, render_error)
