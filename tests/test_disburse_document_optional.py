"""The withdrawal document is optional when disbursing a loan."""
import io
from datetime import datetime, timedelta

import pytest

from app import db
from app.utils.timeutils import today_kampala


@pytest.fixture
def execu(client, make_user, login, app, tmp_path):
    app.config['UPLOAD_FOLDER'] = str(tmp_path)
    login(make_user('Executive'))
    return client


def approved(make_loan):
    loan = make_loan(status='Approved', disbursed=False, disbursement_date=None, due_date=None,
                     approval_date=today_kampala())
    loan.created_at = datetime.utcnow() - timedelta(days=5)
    db.session.commit()
    return loan


def post(client, loan, files=None):
    data = {'disbursement_date': today_kampala().isoformat(), 'withdrawal_reference': 'W1'}
    data.update(files or {})
    return client.post(f'/loans/{loan.id}/disburse', data=data,
                       content_type='multipart/form-data', follow_redirects=True)


def test_disburse_without_document(execu, make_loan):
    loan = approved(make_loan)
    resp = post(execu, loan)
    db.session.refresh(loan)
    assert loan.status == 'Active' and loan.disbursement_document_path is None
    assert 'Loan disbursed successfully' in resp.get_data(as_text=True)


def test_disburse_with_empty_file_field(execu, make_loan):
    loan = approved(make_loan)
    post(execu, loan, {'withdrawal_document': (io.BytesIO(b''), '')})
    db.session.refresh(loan)
    assert loan.status == 'Active' and loan.disbursement_document_path is None


def test_disburse_with_document_still_saves_it(execu, make_loan):
    loan = approved(make_loan)
    post(execu, loan, {'withdrawal_document': (io.BytesIO(b'slip'), 'slip.pdf')})
    db.session.refresh(loan)
    assert loan.status == 'Active'
    assert loan.disbursement_document_path.startswith('disbursements/')


def test_form_no_longer_marks_document_required(execu, make_loan):
    loan = approved(make_loan)
    html = execu.get(f'/loans/{loan.id}/disburse').get_data(as_text=True)
    start = html.index('id="withdrawal_document"')
    tag = html[start:html.index('>', start)]
    assert 'required' not in tag
    assert 'Upload Withdrawal Document (optional)' in html
