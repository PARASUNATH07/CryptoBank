"""Customer pages: wallet dashboard, deposit requests, transfers and history."""

import secrets

from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for

from .. import ledger
from ..db import fetch_page, get_db, get_wallet_by_user
from ..security import customer_required
from ..validation import parse_amount_cents

bp = Blueprint('customer', __name__, url_prefix='/customer')

AMOUNT_ERROR = 'Enter a valid positive amount with at most two decimal places'
HISTORY_SQL = 'SELECT * FROM transactions WHERE sender_wallet = ? OR receiver_wallet = ? ORDER BY id DESC'


@bp.route('/dashboard')
@customer_required
def dashboard():
    db = get_db()
    wallet = get_wallet_by_user(g.user['id'])
    recent = db.execute(
        'SELECT * FROM transactions WHERE sender_wallet = ? OR receiver_wallet = ? ORDER BY id DESC LIMIT 10',
        (wallet['wallet_id'], wallet['wallet_id']),
    ).fetchall()
    requests_ = db.execute(
        'SELECT * FROM money_requests WHERE user_id = ? ORDER BY id DESC LIMIT 5', (g.user['id'],)
    ).fetchall()
    transfer_token = session.setdefault('transfer_token', secrets.token_urlsafe(24))
    return render_template(
        'customer_dashboard.html',
        wallet=wallet,
        recent=recent,
        deposit_requests=requests_,
        transfer_token=transfer_token,
    )


@bp.route('/request_deposit', methods=['POST'])
@customer_required
def request_deposit():
    amount = parse_amount_cents(request.form.get('amount'))
    if amount is None:
        flash(AMOUNT_ERROR, 'danger')
    else:
        try:
            ledger.create_deposit_request(get_db(), g.user['id'], amount)
        except ledger.BankError as error:
            flash(str(error), 'danger')
        else:
            flash('Deposit request sent', 'success')
    return redirect(url_for('customer.dashboard'))


@bp.route('/transfer', methods=['POST'])
@customer_required
def transfer():
    amount = parse_amount_cents(request.form.get('amount'))
    receiver = request.form.get('receiver_wallet', '').strip().upper()
    transfer_token = request.form.get('transfer_token', '')
    if amount is None:
        flash(AMOUNT_ERROR, 'danger')
        return redirect(url_for('customer.dashboard'))
    try:
        if not transfer_token or transfer_token != session.get('transfer_token'):
            raise ledger.BankError('Invalid transfer form. Please try again')
        ledger.transfer(get_db(), g.user['id'], receiver, amount, idempotency_key=transfer_token)
    except ledger.BankError as error:
        flash(str(error), 'danger')
    else:
        session.pop('transfer_token', None)
        flash('Transfer successful', 'success')
    return redirect(url_for('customer.dashboard'))


@bp.route('/transactions')
@customer_required
def transactions():
    wallet = get_wallet_by_user(g.user['id'])
    page = request.args.get('page', 1, type=int)
    rows, has_next = fetch_page(get_db(), HISTORY_SQL, (wallet['wallet_id'], wallet['wallet_id']), page)
    return render_template(
        'transactions.html', title='Transaction History', transactions=rows, page=max(page, 1), has_next=has_next
    )
