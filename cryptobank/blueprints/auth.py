"""Landing page, sign-up, login and logout."""

import base64
import hashlib
import hmac
import secrets
import time
from datetime import UTC, datetime, timedelta

import pyotp
from cryptography.fernet import Fernet, InvalidToken
from flask import Blueprint, current_app, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .. import db as database
from ..ledger import log_action
from ..security import dummy_password_hash, home_endpoint, login_required, password_version
from ..validation import password_error, valid_username

bp = Blueprint('auth', __name__)


def _mfa_fernet():
    key = base64.urlsafe_b64encode(hashlib.sha256(current_app.secret_key.encode()).digest())
    return Fernet(key)


def _encrypt_mfa_secret(secret):
    return _mfa_fernet().encrypt(secret.encode()).decode()


def _decrypt_mfa_secret(secret):
    try:
        return _mfa_fernet().decrypt(secret.encode()).decode()
    except InvalidToken:
        # Existing demonstration databases used plaintext MFA secrets. They are upgraded after a successful login.
        return secret


def _verified_totp_step(secret, code):
    """Return the accepted TOTP time step, or ``None`` when ``code`` is invalid."""
    try:
        totp = pyotp.TOTP(_decrypt_mfa_secret(secret))
        now = int(time.time())
        for offset in (-1, 0, 1):
            candidate_time = now + offset * totp.interval
            # Compare bytes: str comparison raises TypeError on non-ASCII input.
            if secrets.compare_digest(totp.at(candidate_time).encode(), code.encode()):
                return candidate_time // totp.interval
    except ValueError:
        # The stored secret could not be decrypted (SECRET_KEY was rotated) and is not valid base32.
        # Fail the check like any wrong code; the user must be re-enrolled.
        return None
    return None


def _create_recovery_codes(db, user_id):
    codes = [secrets.token_hex(8).upper() for _ in range(10)]
    db.execute('DELETE FROM mfa_recovery_codes WHERE user_id = ?', (user_id,))
    db.executemany(
        'INSERT INTO mfa_recovery_codes (user_id, code_hash, created_at) VALUES (?, ?, ?)',
        [
            (
                user_id,
                f'hmac:{_recovery_code_digest(code)}',
                database.utcnow(),
            )
            for code in codes
        ],
    )
    return codes


def _recovery_code_digest(code):
    normalized = code.replace('-', '').replace(' ', '').upper().encode()
    return hmac.new(current_app.secret_key.encode(), normalized, hashlib.sha256).hexdigest()


def _consume_recovery_code(db, user_id, code):
    rows = db.execute(
        'SELECT id, code_hash FROM mfa_recovery_codes WHERE user_id = ? AND used_at IS NULL', (user_id,)
    ).fetchall()
    for row in rows:
        stored_digest = row['code_hash'].removeprefix('hmac:')
        matches = (
            hmac.compare_digest(stored_digest, _recovery_code_digest(code))
            if row['code_hash'].startswith('hmac:')
            else check_password_hash(row['code_hash'], code)
        )
        if matches:
            result = db.execute(
                'UPDATE mfa_recovery_codes SET used_at = ? WHERE id = ? AND used_at IS NULL',
                (database.utcnow(), row['id']),
            )
            return result.rowcount == 1
    return False


def _consume_totp_code(user, code):
    step = _verified_totp_step(user['mfa_secret'], code)
    if step is None:
        return False
    result = database.get_db().execute(
        'UPDATE users SET mfa_last_step = ?, mfa_secret = ? WHERE id = ? '
        'AND (mfa_last_step IS NULL OR mfa_last_step < ?)',
        (step, _encrypt_mfa_secret(_decrypt_mfa_secret(user['mfa_secret'])), user['id'], step),
    )
    return result.rowcount == 1


def _consume_mfa_credential(user, code):
    if _consume_totp_code(user, code):
        return True
    return _consume_recovery_code(database.get_db(), user['id'], code.upper())


def _record_failed_login(user):
    if user is None:
        return
    db = database.get_db()
    lockout = timedelta(seconds=current_app.config['ACCOUNT_LOCKOUT_SECONDS'])
    locked_until = (datetime.now(UTC) + lockout).isoformat(timespec='seconds')
    max_attempts = current_app.config['LOGIN_MAX_ATTEMPTS']
    db.execute(
        'UPDATE users SET '
        'failed_login_count = CASE WHEN failed_login_count + 1 >= ? THEN 0 ELSE failed_login_count + 1 END, '
        'locked_until = CASE WHEN failed_login_count + 1 >= ? THEN ? ELSE locked_until END WHERE id = ?',
        (max_attempts, max_attempts, locked_until, user['id']),
    )


@bp.route('/')
def index():
    if g.user:
        return redirect(url_for(home_endpoint(g.user)))
    return render_template('index.html')


@bp.get('/healthz')
def healthz():
    return {'status': 'ok'}


@bp.route('/signup', methods=['GET', 'POST'])
def signup():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        problem = None
        if not valid_username(username):
            problem = 'Username must contain 3-32 letters, numbers, or underscores'
        else:
            problem = password_error(password)
        if problem:
            flash(problem, 'danger')
            return redirect(url_for('auth.signup'))
        try:
            database.create_user(username, password, role='customer')
        except database.UserExists:
            flash('Username already exists', 'danger')
            return redirect(url_for('auth.signup'))
        flash('Account created. Please log in.', 'success')
        return redirect(url_for('auth.login'))
    return render_template('signup.html')


@bp.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        throttle = current_app.extensions['login_throttle']
        ip_throttle = current_app.extensions['login_ip_throttle']
        key = (request.remote_addr, username.lower())

        if throttle.is_locked(key) or ip_throttle.is_locked(request.remote_addr):
            flash('Too many failed attempts. Please wait a few minutes and try again.', 'danger')
            return render_template('login.html'), 429

        user = database.get_user_by_username(username)
        stored_hash = user['password_hash'] if user else dummy_password_hash()
        password_valid = check_password_hash(stored_hash, password)
        mfa_code = request.form.get('mfa_code', '').replace(' ', '')
        locked = bool(user and user['locked_until'] and user['locked_until'] > database.utcnow())
        mfa_valid = not user or not user['mfa_enabled']
        # Only spend a one-time credential when the attempt could actually succeed.
        if user and password_valid and user['mfa_enabled'] and not locked:
            mfa_valid = _consume_mfa_credential(user, mfa_code)
        if locked or not password_valid or user is None or not mfa_valid:
            throttle.record_failure(key)
            ip_throttle.record_failure(request.remote_addr)
            if not locked:
                _record_failed_login(user)
            flash('Invalid username or password', 'danger')
            return redirect(url_for('auth.login'))

        throttle.reset(key)
        database.get_db().execute(
            'UPDATE users SET failed_login_count = 0, locked_until = NULL WHERE id = ?', (user['id'],)
        )
        session.clear()  # drop any pre-login state (prevents session fixation)
        session.permanent = True  # sliding idle timeout: PERMANENT_SESSION_LIFETIME
        session['user_id'] = user['id']
        session['pwv'] = password_version(user)
        session['csrf_token'] = secrets.token_urlsafe(32)
        return redirect(url_for(home_endpoint(user)))
    return render_template('login.html')


@bp.route('/logout', methods=['POST'])
def logout():
    session.clear()
    flash('Logged out', 'info')
    return redirect(url_for('auth.index'))


@bp.route('/security/mfa', methods=['GET', 'POST'])
@login_required
def mfa():
    if request.method == 'POST':
        action = request.form.get('action')
        if action == 'enable' and g.user['mfa_enabled']:
            # A stale session may still hold a pending secret from before MFA was enabled elsewhere.
            flash('MFA is already enabled. Disable it first to enrol a different device.', 'warning')
        elif action == 'enable':
            secret = session.get('pending_mfa_secret', '')
            code = request.form.get('code', '').replace(' ', '')
            step = _verified_totp_step(_encrypt_mfa_secret(secret), code) if secret else None
            if secret and step is not None:
                db = database.get_db()
                db.execute(
                    'UPDATE users SET mfa_secret = ?, mfa_enabled = 1, mfa_last_step = ? WHERE id = ?',
                    (_encrypt_mfa_secret(secret), step, g.user['id']),
                )
                session.pop('pending_mfa_secret', None)
                recovery_codes = _create_recovery_codes(db, g.user['id'])
                flash('Authenticator-based MFA is enabled. Save the recovery codes shown below.', 'success')
                return render_template('mfa.html', recovery_codes=recovery_codes)
            else:
                flash('Invalid authenticator code.', 'danger')
        elif (
            action == 'disable'
            and check_password_hash(g.user['password_hash'], request.form.get('password', ''))
            and _consume_totp_code(g.user, request.form.get('code', '').replace(' ', ''))
        ):
            database.get_db().execute(
                'UPDATE users SET mfa_secret = NULL, mfa_enabled = 0, mfa_last_step = NULL WHERE id = ?',
                (g.user['id'],),
            )
            database.get_db().execute('DELETE FROM mfa_recovery_codes WHERE user_id = ?', (g.user['id'],))
            flash('MFA is disabled.', 'info')
        else:
            flash('Current password and a valid authenticator code are required to disable MFA.', 'danger')
        return redirect(url_for('auth.mfa'))
    if not g.user['mfa_enabled']:
        session.setdefault('pending_mfa_secret', pyotp.random_base32())
    secret = session.get('pending_mfa_secret')
    uri = (
        pyotp.TOTP(secret).provisioning_uri(name=g.user['username'], issuer_name=current_app.config['MFA_ISSUER'])
        if secret
        else None
    )
    return render_template('mfa.html', secret=secret, provisioning_uri=uri)


@bp.route('/security/password', methods=['GET', 'POST'])
@login_required
def change_password():
    if request.method == 'POST':
        current = request.form.get('current_password', '')
        new = request.form.get('new_password', '')
        confirm = request.form.get('confirm_password', '')
        throttle = current_app.extensions['login_throttle']
        key = (request.remote_addr, f'pw:{g.user["username"].lower()}')

        if throttle.is_locked(key):
            flash('Too many failed attempts. Please wait a few minutes and try again.', 'danger')
            return render_template('change_password.html'), 429
        mfa_code = request.form.get('mfa_code', '').replace(' ', '')
        password_ok = check_password_hash(g.user['password_hash'], current)
        mfa_ok = password_ok and (not g.user['mfa_enabled'] or _consume_mfa_credential(g.user, mfa_code))
        if not mfa_ok:
            throttle.record_failure(key)
            flash('Current password or authenticator code is incorrect.', 'danger')
        elif new != confirm:
            flash('The new passwords do not match.', 'danger')
        elif new == current:
            flash('Choose a password different from the current one.', 'danger')
        elif password_error(new):
            flash(password_error(new), 'danger')
        else:
            new_hash = generate_password_hash(new, method=current_app.config['PASSWORD_HASH_METHOD'])
            db = database.get_db()
            with database.transaction(db):
                db.execute('UPDATE users SET password_hash = ? WHERE id = ?', (new_hash, g.user['id']))
                if g.user['role'] == 'employee':
                    log_action(db, g.user['id'], 'changed own password')
            throttle.reset(key)
            # Keep this session signed in, but rotate its CSRF token; all other sessions are invalidated.
            session['pwv'] = password_version(database.get_user(g.user['id']))
            session['csrf_token'] = secrets.token_urlsafe(32)
            flash('Password changed. Other sessions have been signed out.', 'success')
            return redirect(url_for('auth.mfa'))
        return redirect(url_for('auth.change_password'))
    return render_template('change_password.html')
