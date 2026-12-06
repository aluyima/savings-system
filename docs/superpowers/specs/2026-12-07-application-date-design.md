# Editable loan application date (short design, approved 2026-12-07)

- New `Loan.applied_on` (Date, nullable; migration `migrations/add_loan_applied_on.py`).
  `Loan.application_date()` returns `applied_on` if set, else the Kampala date of `created_at`
  (which stays the true entry timestamp for audit).
- Apply form: executives/SuperAdmin may enter an application date (optional, default today, not
  in the future); a member applying for themselves cannot backdate (field ignored server-side).
  Backdated entry is audit-logged (`LoanApplicationBackdated`).
- SuperAdmin correction: `POST /loans/<id>/correct-application-date` (reason >= 5 chars, not in
  the future, not after the approval date), audit-logged, noted in `recovery_notes`, borrower +
  executives notified. No effect on interest (runs from disbursement).
- Loan page/list show `application_date()`. Loan numbers keep the creation year.
