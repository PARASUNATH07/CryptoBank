"""Administrator pages: employee management, system report and audit log."""

from flask import Blueprint, flash, g, redirect, render_template, request, url_for

from .. import db as database
from ..db import fetch_page, get_db
from ..ledger import log_action, verify_chain
from ..security import admin_required
from ..validation import password_error, valid_username

bp = Blueprint('admin', __name__, url_prefix='/admin')


@bp.route('/add_employee', methods=['POST'])
@admin_required
def add_employee():
    username = request.form.get('username', '').strip()
    password = request.form.get('password', '')
    is_admin = request.form.get('is_admin') == 'on'
    if not valid_username(username):
        flash('Username must contain 3-32 letters, numbers, or underscores', 'danger')
    elif password_error(password):
        flash(password_error(password), 'danger')
    else:
        db = get_db()
        try:
            with database.transaction(db):
                database.create_user(username, password, role='employee', is_admin=is_admin, db=db)
                log_action(db, g.user['id'], f'added {"admin" if is_admin else "employee"} {username}')
        except database.UserExists:
            flash('Username already exists', 'danger')
        else:
            flash('Employee created', 'success')
    return redirect(url_for('employee.dashboard'))


@bp.route('/reports')
@admin_required
def reports():
    db = get_db()
    scalar = lambda sql: db.execute(sql).fetchone()[0]  # noqa: E731 - tiny local helper
    return render_template(
        'admin_reports.html',
        total_customers=scalar("SELECT COUNT(*) FROM users WHERE role = 'customer'"),
        total_employees=scalar("SELECT COUNT(*) FROM users WHERE role = 'employee'"),
        total_transactions=scalar('SELECT COUNT(*) FROM transactions'),
        system_balance_cents=scalar('SELECT COALESCE(SUM(balance_cents), 0) FROM wallets'),
        status=verify_chain(db),
    )


@bp.route('/audit')
@admin_required
def audit():
    page = request.args.get('page', 1, type=int)
    rows, has_next = fetch_page(
        get_db(),
        'SELECT a.id, a.action, a.timestamp, a.ip_address, a.user_agent, u.username FROM employee_actions a '
        'JOIN users u ON a.employee_id = u.id ORDER BY a.id DESC',
        (), page,
    )
    return render_template('audit.html', actions=rows, page=max(page, 1), has_next=has_next)


@bp.route('/users')
@admin_required
def users():
    page = request.args.get('page', 1, type=int)
    rows, has_next = fetch_page(
        get_db(),
        'SELECT id, username, role, is_admin, mfa_enabled, failed_login_count, locked_until, created_at '
        'FROM users ORDER BY id ASC',
        (), page,
    )
    return render_template(
        'admin_users.html', users=rows, now=database.utcnow(), page=max(page, 1), has_next=has_next
    )


@bp.route('/users/<int:user_id>/unlock', methods=['POST'])
@admin_required
def unlock_user(user_id):
    db = get_db()
    with database.transaction(db):
        user = db.execute('SELECT id, username FROM users WHERE id = ?', (user_id,)).fetchone()
        if user is None:
            flash('User not found', 'danger')
        else:
            db.execute('UPDATE users SET failed_login_count = 0, locked_until = NULL WHERE id = ?', (user_id,))
            log_action(db, g.user['id'], f'unlocked user {user["username"]}')
            flash(f'{user["username"]} is unlocked', 'success')
    return redirect(url_for('admin.users'))
