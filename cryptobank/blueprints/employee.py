"""Employee pages: review deposits, browse customers/transactions, export CSV, view the ledger."""

import csv
import io

from flask import Blueprint, Response, flash, g, redirect, render_template, request, url_for

from .. import ledger
from ..db import fetch_page, get_db
from ..security import employee_required
from ..validation import format_cents

bp = Blueprint('employee', __name__, url_prefix='/employee')

CSV_DANGEROUS_PREFIXES = ('=', '+', '-', '@', '\t', '\r')


def _csv_safe(value):
    """Neutralise spreadsheet formula injection in exported text cells."""
    if isinstance(value, str) and value.startswith(CSV_DANGEROUS_PREFIXES):
        return "'" + value
    return value


@bp.route('/dashboard')
@employee_required
def dashboard():
    db = get_db()
    pending_count = db.execute("SELECT COUNT(*) FROM money_requests WHERE status = 'pending'").fetchone()[0]
    recent = db.execute('SELECT * FROM transactions ORDER BY id DESC LIMIT 10').fetchall()
    return render_template('employee_dashboard.html', pending_count=pending_count, recent=recent)


@bp.route('/requests')
@employee_required
def requests_list():
    rows = get_db().execute(
        'SELECT mr.id, mr.amount_cents, mr.timestamp, u.username '
        "FROM money_requests mr JOIN users u ON mr.user_id = u.id WHERE mr.status = 'pending' ORDER BY mr.id ASC"
    ).fetchall()
    return render_template('employee_requests.html', requests=rows)


@bp.route('/handle_request/<int:req_id>', methods=['POST'])
@employee_required
def handle_request(req_id):
    action = request.form.get('action')
    db = get_db()
    try:
        if action == 'approve':
            ledger.approve_deposit(db, req_id, g.user['id'])
            flash('Request approved and funds credited', 'success')
        elif action == 'reject':
            ledger.reject_deposit(db, req_id, g.user['id'])
            flash('Request rejected', 'info')
        else:
            flash('Unknown action', 'danger')
    except ledger.BankError as error:
        flash(str(error), 'danger')
    return redirect(url_for('employee.requests_list'))


@bp.route('/transactions')
@employee_required
def transactions():
    page = request.args.get('page', 1, type=int)
    rows, has_next = fetch_page(get_db(), 'SELECT * FROM transactions ORDER BY id DESC', (), page)
    return render_template(
        'transactions.html', title='All Transactions', transactions=rows, page=max(page, 1), has_next=has_next
    )


@bp.route('/customers')
@employee_required
def customers():
    page = request.args.get('page', 1, type=int)
    rows, has_next = fetch_page(
        get_db(),
        'SELECT u.id, u.username, u.created_at, w.wallet_id, w.balance_cents '
        "FROM users u LEFT JOIN wallets w ON u.id = w.user_id WHERE u.role = 'customer' ORDER BY u.id ASC",
        (), page,
    )
    return render_template('employee_customers.html', customers=rows, page=max(page, 1), has_next=has_next)


@bp.route('/blocks')
@employee_required
def blocks():
    db = get_db()
    page = request.args.get('page', 1, type=int)
    rows, has_next = fetch_page(db, 'SELECT * FROM blocks ORDER BY id DESC', (), page)
    return render_template(
        'blocks.html', blocks=rows, status=ledger.verify_chain(db), page=max(page, 1), has_next=has_next
    )


@bp.route('/export_transactions')
@employee_required
def export_transactions():
    rows = get_db().execute('SELECT * FROM transactions ORDER BY id ASC').fetchall()
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(['id', 'type', 'sender_wallet', 'receiver_wallet', 'amount', 'status', 'timestamp', 'meta'])
    for row in rows:
        writer.writerow([
            row['id'], _csv_safe(row['type']), _csv_safe(row['sender_wallet']), _csv_safe(row['receiver_wallet']),
            format_cents(row['amount_cents'], grouping=False), _csv_safe(row['status']), row['timestamp'],
            _csv_safe(row['meta']),
        ])
    return Response(
        buffer.getvalue(),
        mimetype='text/csv',
        headers={'Content-Disposition': 'attachment; filename="transactions.csv"'},
    )
