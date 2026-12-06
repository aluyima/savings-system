"""Shared pytest fixtures: an app on a throwaway SQLite file and a loan factory."""
import os
import sys
import tempfile
from datetime import date, timedelta

import pytest

_db_dir = tempfile.mkdtemp(prefix='savings-tests-')
os.environ['DATABASE_URL'] = f"sqlite:///{os.path.join(_db_dir, 'test.db')}"
os.environ['SECRET_KEY'] = 'test-secret'
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from app import create_app, db  # noqa: E402
from app.models import Member, User, Loan  # noqa: E402


@pytest.fixture
def app():
    app = create_app('testing')
    app.config['WTF_CSRF_ENABLED'] = False
    app.config['TESTING'] = True
    with app.app_context():
        db.drop_all()
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


_counter = {'n': 0}


def _make_user(role='Member'):
    _counter['n'] += 1
    n = _counter['n']
    member = Member(member_number=f'OT-{n:03d}', full_name=f'Test Person {n}',
                    phone_primary=f'07000000{n:02d}', date_joined=date(2025, 1, 1),
                    status='Active')
    db.session.add(member)
    db.session.flush()
    user = User(member_id=member.id, username=f'07000000{n:02d}', password_hash='x',
                role=role, must_change_password=False)
    db.session.add(user)
    db.session.commit()
    return user


@pytest.fixture
def make_user(app):
    return _make_user


@pytest.fixture
def login(client):
    def _login(user):
        with client.session_transaction() as s:
            s['_user_id'] = str(user.id)
            s['_fresh'] = True
    return _login


@pytest.fixture
def make_loan(app):
    """Active loan: principal 300000, 10%/month, 2 months, total 360000."""
    def _make(due_in_days=-11, **overrides):
        user = _make_user('Member')
        today = date.today()
        due = today + timedelta(days=due_in_days)
        fields = dict(
            loan_number=f'LN-T-{_counter["n"]:04d}', member_id=user.member_id,
            amount_requested=300000, amount_approved=300000, purpose='test',
            repayment_period_months=2, interest_rate=10, security_type='Collateral',
            status='Active', total_payable=360000, balance=360000, total_paid=0,
            disbursed=True, disbursement_date=due - timedelta(days=60), due_date=due,
        )
        fields.update(overrides)
        loan = Loan(**fields)
        db.session.add(loan)
        db.session.commit()
        return loan
    return _make
