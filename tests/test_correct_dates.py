"""SuperAdmin correction of approval / disbursement dates (Option A: recalculate)."""
from datetime import date, datetime, timedelta

import pytest
from dateutil.relativedelta import relativedelta

from app import db
from app.models import Loan, LoanRepayment, Notification
from app.models.audit import AuditLog
from app.utils.timeutils import today_kampala

TODAY = lambda: today_kampala()
REASON = 'entered with the wrong date'


@pytest.fixture
def admin(client, make_user, login):
    login(make_user('SuperAdmin'))
    return client


def active(make_loan, disbursed_on, approved_on=None, **kw):
    """2-month, 300000 @10% loan disbursed on `disbursed_on`, as the entry flow leaves it."""
    fields = dict(due_in_days=0, disbursement_date=disbursed_on,
                  due_date=disbursed_on + relativedelta(months=2),
                  approval_date=approved_on or disbursed_on - timedelta(days=2))
    fields.update(kw)
    loan = make_loan(**fields)
    loan.created_at = datetime.utcnow() - timedelta(days=400)
    db.session.commit()
    return loan


def fix_disb(client, loan, on, reason=REASON):
    resp = client.post(f'/loans/{loan.id}/correct-disbursement-date',
                       data={'disbursement_date': on.isoformat(), 'reason': reason})
    assert resp.status_code in (302, 403), 'route must exist'
    return resp


def fix_appr(client, loan, on, reason=REASON):
    resp = client.post(f'/loans/{loan.id}/correct-approval-date',
                       data={'approval_date': on.isoformat(), 'reason': reason})
    assert resp.status_code in (302, 403), 'route must exist'
    return resp


# --- access / validation ------------------------------------------------------------

def test_executive_cannot_correct(client, make_user, login, make_loan):
    login(make_user('Executive'))
    loan = active(make_loan, TODAY() - timedelta(days=10))
    assert fix_disb(client, loan, TODAY() - timedelta(days=11)).status_code in (302, 403)
    db.session.refresh(loan)
    assert loan.disbursement_date == TODAY() - timedelta(days=10)


def test_reason_required(admin, make_loan):
    loan = active(make_loan, TODAY() - timedelta(days=10))
    fix_disb(admin, loan, TODAY() - timedelta(days=11), reason='x')
    db.session.refresh(loan)
    assert loan.disbursement_date == TODAY() - timedelta(days=10)


def test_disbursement_future_rejected(admin, make_loan):
    loan = active(make_loan, TODAY() - timedelta(days=10))
    fix_disb(admin, loan, TODAY() + timedelta(days=1))
    db.session.refresh(loan)
    assert loan.disbursement_date == TODAY() - timedelta(days=10)


def test_disbursement_before_approval_rejected(admin, make_loan):
    loan = active(make_loan, TODAY() - timedelta(days=10))      # approved 12 days ago
    fix_disb(admin, loan, TODAY() - timedelta(days=13))
    db.session.refresh(loan)
    assert loan.disbursement_date == TODAY() - timedelta(days=10)


def test_disbursement_after_a_recorded_payment_rejected(admin, make_loan):
    loan = active(make_loan, TODAY() - timedelta(days=30))
    db.session.add(LoanRepayment(loan_id=loan.id, payment_date=TODAY() - timedelta(days=20),
                                 amount_paid=50000, principal_portion=40000, interest_portion=10000,
                                 payment_method='Cash', recorded_by=1))
    db.session.commit()
    fix_disb(admin, loan, TODAY() - timedelta(days=15))          # later than the payment
    db.session.refresh(loan)
    assert loan.disbursement_date == TODAY() - timedelta(days=30)


def test_frozen_loan_blocked(admin, make_loan):
    loan = active(make_loan, TODAY() - timedelta(days=60), interest_frozen=True)
    fix_disb(admin, loan, TODAY() - timedelta(days=61))
    db.session.refresh(loan)
    assert loan.disbursement_date == TODAY() - timedelta(days=60)


def test_non_disbursed_loan_blocked(admin, make_loan):
    loan = make_loan(status='Approved', disbursed=False, disbursement_date=None, due_date=None,
                     approval_date=TODAY())
    fix_disb(admin, loan, TODAY())
    db.session.refresh(loan)
    assert loan.disbursement_date is None


# --- Option A recalculation ---------------------------------------------------------------

def test_move_earlier_adds_elapsed_interest(admin, make_loan):
    # entered as 10 days ago, really disbursed 3 months ago -> one extra month
    loan = active(make_loan, TODAY() - timedelta(days=10), approved_on=TODAY() - timedelta(days=300))
    new = TODAY() - relativedelta(months=3)
    fix_disb(admin, loan, new)
    db.session.refresh(loan)
    assert loan.disbursement_date == new
    assert loan.extension_count == 1 and loan.repayment_period_months == 3
    assert float(loan.total_payable) == 390000 and float(loan.balance) == 390000
    assert loan.due_date == new + relativedelta(months=3)


def test_move_later_removes_wrong_extension(admin, make_loan):
    # was charged an extension (disbursed 3 months ago), really disbursed 10 days ago
    old = TODAY() - relativedelta(months=3)
    loan = active(make_loan, old, approved_on=TODAY() - timedelta(days=300), repayment_period_months=3, extension_count=1,
                  total_payable=390000, balance=390000,
                  due_date=old + relativedelta(months=3))
    fix_disb(admin, loan, TODAY() - timedelta(days=10))
    db.session.refresh(loan)
    assert loan.extension_count == 0 and loan.repayment_period_months == 2
    assert float(loan.total_payable) == 360000 and float(loan.balance) == 360000
    assert loan.due_date == TODAY() - timedelta(days=10) + relativedelta(months=2)


def test_payments_kept_and_balance_recomputed(admin, make_loan):
    loan = active(make_loan, TODAY() - timedelta(days=10), approved_on=TODAY() - timedelta(days=300),
                  total_paid=100000, balance=260000)
    db.session.add(LoanRepayment(loan_id=loan.id, payment_date=TODAY() - timedelta(days=5),
                                 amount_paid=100000, principal_portion=80000, interest_portion=20000,
                                 payment_method='Cash', recorded_by=1))
    db.session.commit()
    fix_disb(admin, loan, TODAY() - relativedelta(months=3))
    db.session.refresh(loan)
    assert LoanRepayment.query.filter_by(loan_id=loan.id).count() == 1
    assert float(loan.total_paid) == 100000
    assert float(loan.balance) == 390000 - 100000


def test_fully_paid_loan_stays_completed_and_is_not_charged(admin, make_loan):
    loan = active(make_loan, TODAY() - timedelta(days=10), approved_on=TODAY() - timedelta(days=300),
                  status='Completed', balance=0,
                  total_paid=360000)
    db.session.add(LoanRepayment(loan_id=loan.id, payment_date=TODAY() - timedelta(days=5),
                                 amount_paid=360000, principal_portion=300000, interest_portion=60000,
                                 payment_method='Cash', recorded_by=1))
    db.session.commit()
    fix_disb(admin, loan, TODAY() - relativedelta(months=3))
    db.session.refresh(loan)
    assert loan.status == 'Completed' and float(loan.balance) == 0 and float(loan.total_payable) == 360000


def test_audit_note_and_notifications(admin, make_loan):
    old = TODAY() - timedelta(days=10)
    loan = active(make_loan, old, approved_on=TODAY() - timedelta(days=300))
    new = TODAY() - timedelta(days=20)
    fix_disb(admin, loan, new)
    db.session.refresh(loan)
    log = AuditLog.query.filter_by(action_type='LoanDisbursementDateCorrected', entity_id=loan.id).first()
    assert log and str(old) in log.description and str(new) in log.description
    assert REASON in loan.recovery_notes
    assert Notification.query.filter(Notification.title.like('%dates corrected%')).count() >= 1


# --- approval date ----------------------------------------------------------------------------

def test_approval_corrected(admin, make_loan):
    loan = active(make_loan, TODAY() - timedelta(days=10))       # approved 12 days ago
    fix_appr(admin, loan, TODAY() - timedelta(days=15))
    db.session.refresh(loan)
    assert loan.approval_date == TODAY() - timedelta(days=15)
    assert AuditLog.query.filter_by(action_type='LoanApprovalDateCorrected').count() == 1


def test_approval_after_disbursement_rejected(admin, make_loan):
    loan = active(make_loan, TODAY() - timedelta(days=10))
    fix_appr(admin, loan, TODAY() - timedelta(days=9))
    db.session.refresh(loan)
    assert loan.approval_date == TODAY() - timedelta(days=12)


def test_approval_before_application_rejected(admin, make_loan):
    loan = active(make_loan, TODAY() - timedelta(days=10))
    loan.created_at = datetime.utcnow() - timedelta(days=5)
    db.session.commit()
    fix_appr(admin, loan, TODAY() - timedelta(days=8))
    db.session.refresh(loan)
    assert loan.approval_date == TODAY() - timedelta(days=12)


def test_card_shown_to_superadmin(admin, make_loan):
    loan = active(make_loan, TODAY() - timedelta(days=10))
    html = admin.get(f'/loans/{loan.id}').get_data(as_text=True)
    assert 'correct-disbursement-date' in html and 'correct-approval-date' in html


def test_card_hidden_from_executive(client, make_user, login, make_loan):
    loan = active(make_loan, TODAY() - timedelta(days=10))
    login(make_user('Executive'))
    assert 'correct-disbursement-date' not in client.get(f'/loans/{loan.id}').get_data(as_text=True)
