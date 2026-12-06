"""Overdue interest is applied when pages are opened, not only by the daily job."""
from app import db

DUE_LATE = -11  # one day past the 10-day grace period


def _exec(make_user, login):
    user = make_user('Executive')
    login(user)
    return user


def _total(loan):
    db.session.refresh(loan)
    return float(loan.total_payable)


def test_view_loan_applies_interest(client, make_user, login, make_loan):
    _exec(make_user, login)
    loan = make_loan(due_in_days=DUE_LATE)
    assert client.get(f'/loans/{loan.id}').status_code == 200
    assert _total(loan) == 390000


def test_list_loans_catches_up_all(client, make_user, login, make_loan):
    _exec(make_user, login)
    a, b = make_loan(due_in_days=DUE_LATE), make_loan(due_in_days=DUE_LATE)
    assert client.get('/loans/').status_code == 200
    assert _total(a) == _total(b) == 390000


def test_repay_page_catches_up(client, make_user, login, make_loan):
    _exec(make_user, login)
    loan = make_loan(due_in_days=DUE_LATE)
    assert client.get(f'/loans/{loan.id}/repay').status_code == 200
    assert _total(loan) == 390000


def test_dashboard_catches_up(client, make_user, login, make_loan):
    _exec(make_user, login)
    loan = make_loan(due_in_days=DUE_LATE)
    assert client.get('/dashboard').status_code == 200
    assert _total(loan) == 390000


def test_member_dashboard_catches_up(client, make_user, login, make_loan):
    loan = make_loan(due_in_days=DUE_LATE)
    login(loan.member.user)
    assert client.get('/dashboard').status_code == 200
    assert _total(loan) == 390000


def test_unauthorised_user_cannot_trigger_catch_up(client, make_user, login, make_loan):
    loan = make_loan(due_in_days=DUE_LATE)
    login(make_user('Member'))  # a different member
    client.get(f'/loans/{loan.id}')
    assert _total(loan) == 360000


def test_frozen_loan_unchanged_everywhere(client, make_user, login, make_loan):
    _exec(make_user, login)
    loan = make_loan(due_in_days=-40, interest_frozen=True)
    for url in (f'/loans/{loan.id}', '/loans/', '/dashboard'):
        assert client.get(url).status_code == 200
    assert _total(loan) == 360000


def test_catch_up_failure_does_not_500(client, make_user, login, make_loan, monkeypatch):
    _exec(make_user, login)
    loan = make_loan(due_in_days=DUE_LATE)

    def boom(*a, **k):
        raise RuntimeError('boom')
    monkeypatch.setattr('app.utils.loan_reminders.apply_overdue_extensions', boom)
    assert client.get(f'/loans/{loan.id}').status_code == 200
    assert client.get('/loans/').status_code == 200
