"""Editing the Contribution Month of an existing contribution."""
from datetime import date

import pytest

from app import db
from app.models import Contribution
from app.models.audit import AuditLog


def add_contribution(user, month, ref='REF1'):
    c = Contribution(member_id=user.member_id, amount=100000, payment_date=date(2026, 6, 1),
                     contribution_month=month, payment_method='Cash', transaction_reference=ref,
                     receipt_number=f'RC-{month}-{ref}', recorded_by=user.id)
    db.session.add(c)
    db.session.commit()
    user.member.update_contribution_stats()
    db.session.commit()
    return c


def edit(client, c, month, **extra):
    data = {'amount': '100000', 'payment_date': '2026-06-01', 'payment_method': 'Cash',
            'transaction_reference': 'REF1', 'contribution_month': month}
    data.update(extra)
    return client.post(f'/contributions/{c.id}/edit', data=data)


@pytest.fixture
def execu(client, make_user, login):
    login(make_user('Executive'))
    return client


def test_month_can_be_changed(execu, make_user):
    member = make_user('Member')
    c = add_contribution(member, '2026-05')
    resp = edit(execu, c, '2026-04')
    assert resp.status_code == 302
    db.session.refresh(c)
    assert c.contribution_month == '2026-04'


def test_invalid_month_rejected(execu, make_user):
    c = add_contribution(make_user('Member'), '2026-05')
    for bad in ('2026-13', 'May 2026', '', '2026-5'):
        edit(execu, c, bad)
        db.session.refresh(c)
        assert c.contribution_month == '2026-05'


def test_streak_and_qualification_recomputed(execu, make_user):
    member = make_user('Member')
    add_contribution(member, '2026-01', 'A')
    add_contribution(member, '2026-02', 'B')
    wrong = add_contribution(member, '2026-04', 'C')     # should have been March
    assert member.member.consecutive_months_paid == 1 and not member.member.qualified_for_benefits
    resp = edit(execu, wrong, '2026-03')
    db.session.refresh(member.member)
    assert member.member.consecutive_months_paid == 3
    assert member.member.qualified_for_benefits is True


def test_audit_log_records_old_and_new_month(execu, make_user):
    c = add_contribution(make_user('Member'), '2026-05')
    edit(execu, c, '2026-04')
    log = AuditLog.query.filter_by(action_type='ContributionMonthChanged', entity_id=c.id).first()
    assert log and '2026-05' in log.description and '2026-04' in log.description


def test_no_audit_when_month_unchanged(execu, make_user):
    c = add_contribution(make_user('Member'), '2026-05')
    edit(execu, c, '2026-05', amount='120000')
    db.session.refresh(c)
    assert float(c.amount) == 120000
    assert AuditLog.query.filter_by(action_type='ContributionMonthChanged').count() == 0


def test_member_cannot_edit(client, make_user, login):
    owner = make_user('Member')
    c = add_contribution(owner, '2026-05')
    login(owner)
    resp = edit(client, c, '2026-04')
    db.session.refresh(c)
    assert c.contribution_month == '2026-05'


def test_edit_form_has_month_input(execu, make_user):
    c = add_contribution(make_user('Member'), '2026-05')
    html = execu.get(f'/contributions/{c.id}/edit').get_data(as_text=True)
    assert 'name="contribution_month"' in html and 'value="2026-05"' in html
