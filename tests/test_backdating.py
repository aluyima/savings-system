"""Backdated approval / disbursement / repayment dates for late-entered loans."""
import io
from datetime import date, datetime, timedelta

import pytest

from app import db
from app.models import Loan, LoanRepayment
from app.models.audit import AuditLog
from app.utils.timeutils import today_kampala

TODAY = lambda: today_kampala()


@pytest.fixture
def exec_client(client, make_user, login, app, tmp_path):
    app.config['UPLOAD_FOLDER'] = str(tmp_path)
    login(make_user('Executive'))
    return client


def pending(make_loan, applied_days_ago=100, **kw):
    loan = make_loan(status='Pending Executive Approval', security_type='Collateral',
                     total_payable=None, balance=None, total_paid=None, disbursed=False,
                     disbursement_date=None, due_date=None, amount_approved=None,
                     executive_approved=False, **kw)
    loan.created_at = datetime.utcnow() - timedelta(days=applied_days_ago)
    db.session.commit()
    return loan


def approve(client, loan, on):
    return client.post(f'/loans/{loan.id}/approve', data={
        'amount_approved': '300000', 'approval_date': on.isoformat()})


def disburse(client, loan, on):
    return client.post(f'/loans/{loan.id}/disburse', data={
        'disbursement_date': on.isoformat(), 'withdrawal_reference': 'W1',
        'withdrawal_document': (io.BytesIO(b'slip'), 'slip.pdf')},
        content_type='multipart/form-data', follow_redirects=True)


# --- approval date -----------------------------------------------------------

def test_approval_date_saved(exec_client, make_loan):
    loan = pending(make_loan)
    on = TODAY() - timedelta(days=40)
    approve(exec_client, loan, on)
    db.session.refresh(loan)
    assert loan.status == 'Approved' and loan.approval_date == on


def test_approval_defaults_to_today(exec_client, make_loan):
    loan = pending(make_loan)
    exec_client.post(f'/loans/{loan.id}/approve', data={'amount_approved': '300000'})
    db.session.refresh(loan)
    assert loan.approval_date == TODAY()


def test_approval_in_future_rejected(exec_client, make_loan):
    loan = pending(make_loan)
    approve(exec_client, loan, TODAY() + timedelta(days=1))
    db.session.refresh(loan)
    assert loan.status == 'Pending Executive Approval'


def test_approval_before_application_rejected(exec_client, make_loan):
    loan = pending(make_loan, applied_days_ago=10)
    approve(exec_client, loan, TODAY() - timedelta(days=30))
    db.session.refresh(loan)
    assert loan.status == 'Pending Executive Approval'


def test_approval_same_day_as_application_allowed(exec_client, make_loan):
    loan = pending(make_loan, applied_days_ago=0)
    approve(exec_client, loan, TODAY())
    db.session.refresh(loan)
    assert loan.status == 'Approved'


def test_backdated_approval_audited(exec_client, make_loan):
    loan = pending(make_loan)
    approve(exec_client, loan, TODAY() - timedelta(days=40))
    log = AuditLog.query.filter_by(action_type='LoanApprovalBackdated', entity_id=loan.id).first()
    assert log is not None and str(TODAY() - timedelta(days=40)) in log.description


# --- disbursement ---------------------------------------------------------------

def approved(make_loan, approved_on):
    loan = make_loan(status='Approved', disbursed=False, disbursement_date=None, due_date=None,
                     approval_date=approved_on)
    loan.created_at = datetime.utcnow() - timedelta(days=200)
    db.session.commit()
    return loan


def test_disbursement_before_approval_rejected(exec_client, make_loan):
    loan = approved(make_loan, TODAY() - timedelta(days=20))
    disburse(exec_client, loan, TODAY() - timedelta(days=21))
    db.session.refresh(loan)
    assert loan.status == 'Approved'


def test_disbursement_same_day_as_approval_allowed(exec_client, make_loan):
    on = TODAY() - timedelta(days=5)
    loan = approved(make_loan, on)
    disburse(exec_client, loan, on)
    db.session.refresh(loan)
    assert loan.status == 'Active' and loan.disbursement_date == on


def test_disbursement_in_future_rejected(exec_client, make_loan):
    loan = approved(make_loan, TODAY())
    disburse(exec_client, loan, TODAY() + timedelta(days=1))
    db.session.refresh(loan)
    assert loan.status == 'Approved'


def test_backdated_disbursement_charges_elapsed_interest_immediately(exec_client, make_loan):
    # 2-month loan disbursed ~3 months ago: due a month ago -> one extra month of 10%
    from dateutil.relativedelta import relativedelta
    on = TODAY() - relativedelta(months=3)
    loan = approved(make_loan, on)
    loan.total_payable = loan.balance = 360000
    db.session.commit()
    resp = disburse(exec_client, loan, on)
    db.session.refresh(loan)
    assert loan.extension_count == 1
    assert float(loan.total_payable) == 390000 and float(loan.balance) == 390000
    assert 'Interest of UGX 30,000' in resp.get_data(as_text=True)


def test_current_disbursement_charges_nothing(exec_client, make_loan):
    loan = approved(make_loan, TODAY())
    loan.total_payable = loan.balance = 360000
    db.session.commit()
    disburse(exec_client, loan, TODAY())
    db.session.refresh(loan)
    assert (loan.extension_count or 0) == 0 and float(loan.total_payable) == 360000


def test_backdated_disbursement_audited(exec_client, make_loan):
    on = TODAY() - timedelta(days=3)
    loan = approved(make_loan, on)
    disburse(exec_client, loan, on)
    assert AuditLog.query.filter_by(action_type='LoanDisbursementBackdated',
                                    entity_id=loan.id).count() == 1


# --- repayment dates ----------------------------------------------------------------

def repay(client, loan, on):
    return client.post(f'/loans/{loan.id}/repay', data={
        'amount': '50000', 'payment_date': on.isoformat(), 'payment_method': 'Cash'})


def test_repayment_before_disbursement_rejected(exec_client, make_loan):
    loan = make_loan(due_in_days=30)           # disbursed 30 days before due - 60 -> well in the past
    repay(exec_client, loan, loan.disbursement_date - timedelta(days=1))
    assert LoanRepayment.query.filter_by(loan_id=loan.id).count() == 0


def test_repayment_on_disbursement_day_allowed(exec_client, make_loan):
    loan = make_loan(due_in_days=30)
    repay(exec_client, loan, loan.disbursement_date)
    assert LoanRepayment.query.filter_by(loan_id=loan.id).count() == 1


def test_repayment_in_future_rejected(exec_client, make_loan):
    loan = make_loan(due_in_days=30)
    repay(exec_client, loan, TODAY() + timedelta(days=1))
    assert LoanRepayment.query.filter_by(loan_id=loan.id).count() == 0


# --- forms render the new fields/limits ------------------------------------------------

def test_forms_show_date_fields(exec_client, make_loan):
    loan = pending(make_loan)
    html = exec_client.get(f'/loans/{loan.id}').get_data(as_text=True)
    assert 'name="approval_date"' in html and f'max="{TODAY().isoformat()}"' in html
    appr = approved(make_loan, TODAY() - timedelta(days=9))
    html = exec_client.get(f'/loans/{appr.id}/disburse').get_data(as_text=True)
    assert f'min="{(TODAY() - timedelta(days=9)).isoformat()}"' in html
    act = make_loan(due_in_days=30)
    html = exec_client.get(f'/loans/{act.id}/repay').get_data(as_text=True)
    assert f'min="{act.disbursement_date.isoformat()}"' in html
