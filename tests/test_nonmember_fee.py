"""Non-member loans and the 20,000 / 40,000 application fee."""
from app import db
from app.models import Loan


def _apply(client, make_user, login, **extra):
    borrower = make_user('Member')
    borrower.member.consecutive_months_paid = 3
    db.session.commit()
    login(make_user('Executive'))
    data = {'member_id': str(borrower.member_id), 'amount_requested': '100000',
            'purpose': 'stock', 'repayment_period_months': '2',
            'security_type': 'Collateral', 'collateral_description': 'land',
            'collateral_value': '200000'}
    data.update(extra)
    resp = client.post('/loans/apply', data=data)
    assert resp.status_code in (302, 200)
    return Loan.query.order_by(Loan.id.desc()).first()


def test_default_fee_member_is_20000(make_loan):
    assert make_loan().application_fee_default() == 20000


def test_default_fee_non_member_is_40000(make_loan):
    assert make_loan(is_non_member=True).application_fee_default() == 40000


def test_null_flag_treated_as_member(make_loan):
    loan = make_loan(is_non_member=None)
    assert loan.application_fee_default() == 20000


def test_apply_with_non_member_flag_saves_fields(client, make_user, login):
    loan = _apply(client, make_user, login, is_non_member='on',
                  non_member_name='Jane Outsider', non_member_phone='0772000111')
    assert loan.is_non_member is True
    assert (loan.non_member_name, loan.non_member_phone) == ('Jane Outsider', '0772000111')


def test_non_member_blank_details_accepted(client, make_user, login):
    loan = _apply(client, make_user, login, is_non_member='on')
    assert loan is not None and loan.is_non_member is True
    assert not loan.non_member_name


def test_apply_without_flag_is_member_loan(client, make_user, login):
    loan = _apply(client, make_user, login)
    assert not loan.is_non_member


def test_fee_form_prefilled_for_non_member(client, make_user, login, make_loan):
    login(make_user('Executive'))
    loan = make_loan(due_in_days=5, is_non_member=True)
    assert 'value="40000"' in client.get(f'/loans/{loan.id}').get_data(as_text=True)


def test_recorded_fee_shown_instead_of_default(client, make_user, login, make_loan):
    login(make_user('Executive'))
    loan = make_loan(due_in_days=5, is_non_member=True, application_fee_paid=True,
                     application_fee_amount=35000)
    html = client.get(f'/loans/{loan.id}').get_data(as_text=True)
    assert 'value="35000' in html and 'value="40000"' not in html


def test_fee_override_saved(client, make_user, login, make_loan):
    login(make_user('Executive'))
    loan = make_loan(due_in_days=5, is_non_member=True)
    client.post(f'/loans/{loan.id}/application-fee', data={'amount': '35000'})
    db.session.refresh(loan)
    assert float(loan.application_fee_amount) == 35000


def test_fee_non_numeric_no_500(client, make_user, login, make_loan):
    login(make_user('Executive'))
    loan = make_loan(due_in_days=5)
    assert client.post(f'/loans/{loan.id}/application-fee',
                       data={'amount': 'abc'}).status_code == 302


def test_extension_does_not_change_fee(make_loan):
    from app.utils.loan_reminders import apply_overdue_extensions
    loan = make_loan(due_in_days=-11, application_fee_paid=True, application_fee_amount=20000)
    apply_overdue_extensions()
    db.session.refresh(loan)
    assert float(loan.application_fee_amount) == 20000
