"""Editable loan application date."""
from datetime import date, datetime, timedelta

import pytest

from app import db
from app.models import Loan
from app.models.audit import AuditLog
from app.utils.timeutils import today_kampala

TODAY = lambda: today_kampala()


def apply_as(client, user, login, borrower_user, **extra):
    borrower_user.member.consecutive_months_paid = 3
    db.session.commit()
    login(user)
    data = {'member_id': str(borrower_user.member_id), 'amount_requested': '100000',
            'purpose': 'stock', 'repayment_period_months': '2', 'security_type': 'Collateral',
            'collateral_description': 'land', 'collateral_value': '200000'}
    data.update(extra)
    resp = client.post('/loans/apply', data=data)
    assert resp.status_code == 302
    return Loan.query.order_by(Loan.id.desc()).first()


# --- model -----------------------------------------------------------------------------

def test_application_date_falls_back_to_created_at(make_loan):
    loan = make_loan()
    loan.created_at = datetime(2026, 12, 6, 22, 30)          # 7 Dec in Kampala
    assert loan.application_date() == date(2026, 12, 7)


def test_applied_on_overrides_created_at(make_loan):
    loan = make_loan(applied_on=date(2026, 5, 1))
    assert loan.application_date() == date(2026, 5, 1)


# --- apply form ---------------------------------------------------------------------------

def test_executive_can_set_application_date(client, make_user, login):
    on = TODAY() - timedelta(days=30)
    loan = apply_as(client, make_user('Executive'), login, make_user('Member'),
                    applied_on=on.isoformat())
    assert loan.applied_on == on and loan.application_date() == on
    assert AuditLog.query.filter_by(action_type='LoanApplicationBackdated', entity_id=loan.id).count() == 1


def test_superadmin_can_set_application_date(client, make_user, login):
    on = TODAY() - timedelta(days=3)
    loan = apply_as(client, make_user('SuperAdmin'), login, make_user('Member'),
                    applied_on=on.isoformat())
    assert loan.applied_on == on


def test_blank_application_date_means_today(client, make_user, login):
    loan = apply_as(client, make_user('Executive'), login, make_user('Member'), applied_on='')
    assert loan.application_date() == TODAY()
    assert AuditLog.query.filter_by(action_type='LoanApplicationBackdated').count() == 0


def test_future_application_date_rejected(client, make_user, login):
    borrower = make_user('Member')
    borrower.member.consecutive_months_paid = 3
    db.session.commit()
    login(make_user('Executive'))
    before = Loan.query.count()
    client.post('/loans/apply', data={
        'member_id': str(borrower.member_id), 'amount_requested': '100000', 'purpose': 'x',
        'repayment_period_months': '2', 'security_type': 'Collateral',
        'collateral_description': 'land', 'collateral_value': '200000',
        'applied_on': (TODAY() + timedelta(days=1)).isoformat()})
    assert Loan.query.count() == before


def test_member_cannot_backdate_own_application(client, make_user, login):
    member = make_user('Member')
    loan = apply_as(client, member, login, member,
                    applied_on=(TODAY() - timedelta(days=30)).isoformat())
    assert loan.applied_on is None and loan.application_date() == TODAY()


# --- correction (SuperAdmin) -----------------------------------------------------------------

def fix(client, loan, on, reason='typed the wrong date'):
    resp = client.post(f'/loans/{loan.id}/correct-application-date',
                       data={'applied_on': on.isoformat(), 'reason': reason})
    assert resp.status_code in (302, 403), 'route must exist'
    return resp


@pytest.fixture
def admin(client, make_user, login):
    login(make_user('SuperAdmin'))
    return client


def test_superadmin_corrects_application_date(admin, make_loan):
    loan = make_loan(approval_date=TODAY() - timedelta(days=5))
    on = TODAY() - timedelta(days=20)
    fix(admin, loan, on)
    db.session.refresh(loan)
    assert loan.applied_on == on
    assert AuditLog.query.filter_by(action_type='LoanApplicationDateCorrected', entity_id=loan.id).count() == 1
    assert 'typed the wrong date' in loan.recovery_notes


def test_application_after_approval_rejected(admin, make_loan):
    loan = make_loan(approval_date=TODAY() - timedelta(days=10))
    fix(admin, loan, TODAY() - timedelta(days=5))
    db.session.refresh(loan)
    assert loan.applied_on is None


def test_application_same_day_as_approval_allowed(admin, make_loan):
    appr = TODAY() - timedelta(days=10)
    loan = make_loan(approval_date=appr)
    fix(admin, loan, appr)
    db.session.refresh(loan)
    assert loan.applied_on == appr


def test_correction_needs_reason_and_non_future(admin, make_loan):
    loan = make_loan()
    fix(admin, loan, TODAY() - timedelta(days=2), reason='x')
    fix(admin, loan, TODAY() + timedelta(days=1))
    db.session.refresh(loan)
    assert loan.applied_on is None


def test_executive_cannot_correct_application_date(client, make_user, login, make_loan):
    login(make_user('Executive'))
    loan = make_loan()
    fix(client, loan, TODAY() - timedelta(days=2))
    db.session.refresh(loan)
    assert loan.applied_on is None


def test_pages_show_application_date(admin, make_loan):
    loan = make_loan(applied_on=date(2026, 5, 1))
    assert '01/05/2026' in admin.get(f'/loans/{loan.id}').get_data(as_text=True)
    assert '01/05/2026' in admin.get('/loans/').get_data(as_text=True)
