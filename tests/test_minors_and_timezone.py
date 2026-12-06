"""Timezone (fixed to Africa/Kampala) and the review's deferred minors."""
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import update

from app import db
from app.models import Loan, Notification
from app.utils import loan_reminders
from app.utils.loan_reminders import apply_overdue_extensions


def freeze_utc(monkeypatch, y, m, d, h, mi=0):
    monkeypatch.setattr('app.utils.timeutils._utc_now', lambda: datetime(y, m, d, h, mi))


# --- timezone ----------------------------------------------------------------

def test_today_kampala_rolls_over_at_21_utc(monkeypatch):
    from app.utils.timeutils import today_kampala, now_kampala
    freeze_utc(monkeypatch, 2026, 12, 6, 22, 30)
    assert today_kampala() == date(2026, 12, 7)
    assert now_kampala() == datetime(2026, 12, 7, 1, 30)


def test_overdue_boundary_uses_kampala_date(monkeypatch, make_loan, app):
    freeze_utc(monkeypatch, 2026, 12, 6, 22, 30)          # Kampala: 7 Dec
    on_edge = make_loan(due_in_days=0, due_date=date(2026, 11, 27))   # 10 days late in Kampala
    late = make_loan(due_in_days=0, due_date=date(2026, 11, 26))      # 11 days late in Kampala
    apply_overdue_extensions()
    db.session.refresh(on_edge)
    db.session.refresh(late)
    assert (on_edge.extension_count or 0) == 0
    assert late.extension_count == 1


# --- race: catch-up must not overwrite a concurrent change --------------------

def test_catch_up_does_not_overwrite_concurrent_update(monkeypatch, make_loan):
    loan = make_loan(due_in_days=-11)
    original = loan_reminders._plan_extension

    def plan_then_concurrent_write(*a, **k):
        plan = original(*a, **k)
        # another request catches up AND records a 100,000 repayment in between
        db.session.execute(update(Loan).where(Loan.id == loan.id).values(
            due_date=plan[2], total_payable=390000, balance=290000, total_paid=100000,
            extension_count=1, repayment_period_months=3
        ).execution_options(synchronize_session=False))   # as another connection would
        return plan
    monkeypatch.setattr(loan_reminders, '_plan_extension', plan_then_concurrent_write)
    result = apply_overdue_extensions()
    db.session.refresh(loan)
    assert result['loans_extended'] == 0
    assert float(loan.balance) == 290000 and float(loan.total_paid) == 100000
    assert not loan.recovery_notes


# --- notification failure must not poison the run -----------------------------

def test_notification_failure_rolls_back_and_continues(monkeypatch, make_loan):
    a, b = make_loan(due_in_days=-11), make_loan(due_in_days=-11)

    def bad_notify(loan, *args):
        db.session.add(Loan(loan_number=a.loan_number, member_id=a.member_id,
                            amount_requested=1, purpose='x', repayment_period_months=1,
                            interest_rate=1, security_type='Collateral'))
        db.session.commit()   # IntegrityError: duplicate loan_number
    monkeypatch.setattr(loan_reminders, '_notify_extension', bad_notify)
    result = apply_overdue_extensions()
    assert result['loans_extended'] == 2
    db.session.refresh(a)
    db.session.refresh(b)
    assert a.extension_count == b.extension_count == 1


# --- unfreeze: calendar days in Kampala ---------------------------------------

def test_unfreeze_shifts_due_date_by_calendar_days(monkeypatch, client, make_user, login, make_loan):
    freeze_utc(monkeypatch, 2026, 12, 6, 5)               # 06 Dec 08:00 Kampala
    loan = make_loan(due_in_days=0, due_date=date(2026, 11, 26), interest_frozen=True,
                     interest_frozen_date=datetime(2026, 12, 4, 20, 0))   # Kampala wall clock
    login(make_user('SuperAdmin'))
    client.post(f'/loans/{loan.id}/unfreeze-interest', data={'reason': 'resume after talks'})
    db.session.refresh(loan)
    assert loan.due_date == date(2026, 11, 28)            # 2 calendar days, not floor(1.5)=1


# --- fee of 0, rate display, shorten ------------------------------------------

def test_recorded_zero_fee_not_replaced_by_default(client, make_user, login, make_loan):
    login(make_user('Executive'))
    loan = make_loan(due_in_days=5, application_fee_paid=True, application_fee_amount=0)
    html = client.get(f'/loans/{loan.id}').get_data(as_text=True)
    assert 'value="0' in html and 'value="20000"' not in html


def test_fractional_rate_displayed_in_full(client, make_user, login, make_loan):
    login(make_user('Executive'))
    loan = make_loan(due_in_days=5, interest_rate=7.5)
    assert '7.5%' in client.get(f'/loans/{loan.id}').get_data(as_text=True)


def test_shortening_resets_extension_count(client, make_user, login, make_loan):
    login(make_user('Executive'))
    loan = make_loan(due_in_days=5, repayment_period_months=3, extension_count=1)
    client.post(f'/loans/{loan.id}/shorten', data={'repayment_period_months': '1'})
    db.session.refresh(loan)
    assert loan.repayment_period_months == 1 and loan.extension_count == 0


# --- scoping / more pages catch up ---------------------------------------------

def test_member_dashboard_only_touches_own_loans(client, login, make_loan):
    mine, other = make_loan(due_in_days=-11), make_loan(due_in_days=-11)
    login(mine.member.user)
    client.get('/dashboard')
    db.session.refresh(mine)
    db.session.refresh(other)
    assert mine.extension_count == 1 and (other.extension_count or 0) == 0


def test_member_page_and_reports_catch_up(client, make_user, login, make_loan):
    login(make_user('Executive'))
    a, b, c = (make_loan(due_in_days=-11) for _ in range(3))
    assert client.get(f'/members/{a.member_id}').status_code == 200
    assert client.get('/reports/loans').status_code == 200
    assert client.get(f'/reports/member-statement/{c.member_id}').status_code == 200
    for loan in (a, b, c):
        db.session.refresh(loan)
        assert loan.extension_count == 1


# --- legacy extensions back-fill -------------------------------------------------

def test_count_extensions_in_notes():
    notes = ("[01/10/2026] Auto-extended 2 month(s) for being more than 10 days overdue; added x\n"
             "[05/11/2026] Auto-extended 1 month(s) for being more than 10 days overdue; added y\n"
             "[x] Interest frozen by admin")
    assert loan_reminders.count_extensions_in_notes(notes) == 3
    assert loan_reminders.count_extensions_in_notes(None) == 0
