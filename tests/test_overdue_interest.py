"""Overdue auto-extension: boundary, catch-up, idempotency, freeze, scoping."""
from datetime import date

from app import db
from app.utils.loan_reminders import apply_overdue_extensions

MONTH_INTEREST = 30000  # 300000 x 10%


def test_exactly_grace_days_not_charged(make_loan):
    loan = make_loan(due_in_days=-10)
    assert apply_overdue_extensions()['loans_extended'] == 0
    assert float(loan.total_payable) == 360000


def test_eleven_days_charged_once(make_loan):
    loan = make_loan(due_in_days=-11)
    old_due = loan.due_date
    result = apply_overdue_extensions()
    db.session.refresh(loan)
    assert result['loans_extended'] == 1
    assert float(loan.total_payable) == 360000 + MONTH_INTEREST
    assert float(loan.balance) == 360000 + MONTH_INTEREST
    assert loan.repayment_period_months == 3
    assert loan.extension_count == 1
    assert loan.due_date > old_due
    assert 'Auto-extended' in loan.recovery_notes


def test_catch_up_multiple_months(make_loan):
    loan = make_loan(due_in_days=-70)
    apply_overdue_extensions()
    db.session.refresh(loan)
    assert loan.extension_count >= 2
    assert (date.today() - loan.due_date).days <= 10
    assert float(loan.total_payable) == 360000 + MONTH_INTEREST * loan.extension_count


def test_idempotent_same_day(make_loan):
    loan = make_loan(due_in_days=-11)
    apply_overdue_extensions()
    total = float(loan.total_payable)
    assert apply_overdue_extensions()['loans_extended'] == 0
    db.session.refresh(loan)
    assert float(loan.total_payable) == total


def test_frozen_loan_skipped(make_loan):
    loan = make_loan(due_in_days=-40, interest_frozen=True)
    assert apply_overdue_extensions()['loans_extended'] == 0
    assert float(loan.total_payable) == 360000


def test_completed_or_zero_balance_skipped(make_loan):
    done = make_loan(due_in_days=-40, status='Completed', balance=0)
    paid = make_loan(due_in_days=-40, balance=0)
    assert apply_overdue_extensions()['loans_extended'] == 0
    assert float(done.total_payable) == float(paid.total_payable) == 360000


def test_loan_id_scope(make_loan):
    a = make_loan(due_in_days=-11)
    b = make_loan(due_in_days=-11)
    apply_overdue_extensions(loan_id=a.id)
    db.session.refresh(a)
    db.session.refresh(b)
    assert a.extension_count == 1
    assert (b.extension_count or 0) == 0


# --- next_charge_info / loan page -------------------------------------------

from datetime import timedelta


def test_next_charge_info_dates_and_amount(make_loan):
    loan = make_loan(due_in_days=3)
    info = loan.next_charge_info(grace_days=10)
    assert info == {'date': loan.due_date + timedelta(days=11), 'amount': 30000.0,
                    'frozen': False, 'extension_count': 0}


def test_next_charge_info_frozen_flag(make_loan):
    assert make_loan(due_in_days=3, interest_frozen=True).next_charge_info(10)['frozen'] is True


def test_next_charge_info_none_when_not_accruing(make_loan):
    assert make_loan(status='Completed', balance=0).next_charge_info(10) is None


def test_page_shows_extension_and_next_charge(client, make_user, login, make_loan):
    login(make_user('Executive'))
    loan = make_loan(due_in_days=-11)
    html = client.get(f'/loans/{loan.id}').get_data(as_text=True)
    db.session.refresh(loan)
    assert 'Extended 1 time' in html
    assert (loan.due_date + timedelta(days=11)).strftime('%d/%m/%Y') in html


def test_page_shows_frozen_notice(client, make_user, login, make_loan):
    login(make_user('Executive'))
    loan = make_loan(due_in_days=-40, interest_frozen=True)
    assert 'Interest frozen' in client.get(f'/loans/{loan.id}').get_data(as_text=True)


# --- dry run (preview before the first deliberate run) ----------------------

def test_dry_run_reports_but_changes_nothing(make_loan):
    loan = make_loan(due_in_days=-70)
    before = (float(loan.total_payable), loan.due_date, loan.extension_count)
    result = apply_overdue_extensions(dry_run=True)
    db.session.refresh(loan)
    assert (float(loan.total_payable), loan.due_date, loan.extension_count) == before
    assert not loan.recovery_notes
    assert result['loans_extended'] == 1
    _, months, interest = result['details'][0]
    assert months >= 2 and interest == MONTH_INTEREST * months


def test_dry_run_matches_real_run(make_loan):
    make_loan(due_in_days=-70)
    projected = apply_overdue_extensions(dry_run=True)['details']
    real = apply_overdue_extensions()['details']
    assert projected == real
