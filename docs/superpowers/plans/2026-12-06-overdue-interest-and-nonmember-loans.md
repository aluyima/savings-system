# Overdue Interest Catch-up + Non-member Loans Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Make overdue-loan interest apply whenever anyone looks (not only via the unscheduled cron job), explain it on the loan page, and support non-member loans with the 40,000 vs 20,000 application fee.

**Architecture:** Reuse `apply_overdue_extensions()` (made idempotent and optionally scoped to one loan) as a safe "catch-up" called from the loan list/view/repay routes and the dashboards, in addition to the daily CLI job. Add non-member columns + fee settings. No derived/on-the-fly interest.

**Tech Stack:** Flask 3, Flask-SQLAlchemy, SQLite, Jinja2/Bootstrap 5, python-dateutil, pytest (new, dev only).

**Spec:** `docs/superpowers/specs/2026-12-06-overdue-interest-and-nonmember-loans-design.md`

## Global Constraints

- Interest: 10%/month of principal, simple, from `interest_rate` on the loan (config `LOAN_INTEREST_RATE=10.00`).
- Extension: when `(today - due_date).days > LOAN_EXTENSION_GRACE_DAYS` (10; strictly greater) add one month's interest, `repayment_period_months += 1`, `due_date += 1 month`; repeat; no cap; never set `Defaulted`.
- Frozen loans (`interest_frozen` true) are never extended. Only status `Active`/`Disbursed` with `balance > 0`.
- Application fee: `LOAN_APPLICATION_FEE_MEMBER=20000`, `LOAN_APPLICATION_FEE_NON_MEMBER=40000`; once per loan; separate from `total_payable`; never re-charged on extension. Executive may override the amount.
- Business-rule change must touch: `.env.example`, factory default in `app/__init__.py`, `SystemSetting.initialize_defaults` seed (`app/models/system.py`), stale literals.
- Schema change = standalone idempotent script in `migrations/` (pattern: `migrations/add_loan_application_fee.py`) + model columns. No Alembic.
- Money columns `Numeric(15,2)`; catch `decimal.InvalidOperation` around `Decimal(...)`.
- UI reads rules from `config.*` / settings, no hardcoded literals.
- Commit trailer: `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.

## Review Focus

- A loan exactly 10 days past due is NOT charged; 11 days is charged once. (Task 1)
- A loan 35+ days overdue is caught up by several months in one call, and ends within grace. (Task 1)
- Catch-up and the CLI job running the same day never double-charge. (Task 1)
- A frozen loan opened on its page, list and dashboard stays unchanged. (Task 2)
- A failure inside catch-up must not turn a page into a 500 and must roll back. (Task 2)
- Non-member checked with blank name/phone is accepted. (Task 4)
- Executive overriding the pre-filled fee saves the typed amount; non-numeric fee input does not 500. (Task 4)
- Existing loans (NULL `is_non_member`) behave as member loans. (Task 4)

---

## File Structure

- Modify `app/models/loan.py` — new columns, `extend_one_month` increments counter, `next_charge_info()`, `application_fee_default()`, docstring fix.
- Modify `app/utils/loan_reminders.py` — `apply_overdue_extensions(grace_days=None, loan_id=None)`, new `catch_up_overdue_interest(loan_id=None)`.
- Modify `app/routes/loans.py`, `app/routes/main.py` — catch-up hooks; non-member handling in `apply`, `edit_loan`, fee form data.
- Modify templates `loans/view.html`, `loans/apply.html`, `loans/edit.html`.
- Modify `app/__init__.py`, `app/models/system.py`, `.env.example` — fee settings; fix stale 5.00 seed.
- Create `migrations/add_loan_nonmember_and_extensions.py`.
- Create `tests/conftest.py`, `tests/test_overdue_interest.py`, `tests/test_catch_up_routes.py`, `tests/test_nonmember_fee.py`; add `pytest` to `requirements.txt`.
- Modify `CLAUDE.md` — document the rules.

---

### Task 1: Test harness + idempotent, loan-scoped extension logic

**Files:**
- Create: `tests/conftest.py`, `tests/test_overdue_interest.py`
- Modify: `requirements.txt` (add `pytest`), `app/models/loan.py`, `app/utils/loan_reminders.py`, `app/models/system.py` (seed `LOAN_INTEREST_RATE` `'5.00'` → `'10.00'`; fix docstring in `calculate_total_payable` to 10%)

**Interfaces:**
- Produces: pytest fixtures `app`, `client`, `make_loan(**overrides) -> Loan` (Active loan: principal 300000, rate 10, period 2, total_payable 360000, balance 360000, disbursement/due dates settable via `due_in_days=` offset from today); `Loan.extension_count` (Integer, default 0); `apply_overdue_extensions(grace_days: int|None = None, loan_id: int|None = None) -> dict` (same return shape as today).

- [ ] **Step 1: Harness.** Add `pytest` to `requirements.txt`. `tests/conftest.py`: set `DATABASE_URL` to an absolute temp-file SQLite path and a test `SECRET_KEY` *before* importing `app`; `app` fixture calls `create_app('testing')`, `db.create_all()` inside app context, drops at teardown; `make_loan` fixture creates User+Member (role Member, Active) and the Loan. Run `pytest -q` with a trivial test to confirm it collects (builder resolves any `create_app` quirks, e.g. relative-SQLite rewriting, CSRF — set `WTF_CSRF_ENABLED=False` on the test app).
- [ ] **Step 2: Failing tests** in `tests/test_overdue_interest.py` (principal 300000, rate 10 → one month's interest = 30000):
  - `test_exactly_grace_days_not_charged`: due 10 days ago → `apply_overdue_extensions()` extends 0; `total_payable == 360000`.
  - `test_eleven_days_charged_once`: due 11 days ago → total_payable 390000, balance 390000, `repayment_period_months == 3`, `extension_count == 1`, due_date moved +1 month, note appended to `recovery_notes`.
  - `test_catch_up_multiple_months`: due 70 days ago → every month added until `(today - due_date).days <= 10`; `total_payable == 360000 + 30000*extension_count`; `extension_count >= 2`.
  - `test_idempotent_same_day`: call twice → second returns `loans_extended == 0`, totals unchanged.
  - `test_frozen_loan_skipped`, `test_completed_or_zero_balance_skipped`.
  - `test_loan_id_scope`: two overdue loans, `apply_overdue_extensions(loan_id=a.id)` changes only `a`.
- [ ] **Step 3: Run** `pytest tests/test_overdue_interest.py -v` → expect FAIL (`extension_count` / `loan_id` missing).
- [ ] **Step 4: Implement.** `Loan.extension_count = db.Column(db.Integer, default=0)`; `extend_one_month()` does `self.extension_count = (self.extension_count or 0) + 1`. Add `loan_id` filter to the query in `apply_overdue_extensions`. Apply the seed/docstring fixes.
- [ ] **Step 5: Run** the file → all PASS.
- [ ] **Step 6: Commit** `git add -A tests requirements.txt app && git commit -m "Make overdue extension loan-scopable and count extensions"` (with trailer).

---

### Task 2: Catch-up on access

**Files:**
- Modify: `app/utils/loan_reminders.py`, `app/routes/loans.py` (`list_loans`, `view_loan`, `record_repayment`), `app/routes/main.py` (`executive_dashboard`, `member_dashboard`)
- Test: `tests/test_catch_up_routes.py`

**Interfaces:**
- Consumes: `apply_overdue_extensions(grace_days=None, loan_id=None)` from Task 1.
- Produces: `catch_up_overdue_interest(loan_id: int | None = None) -> None` in `app/utils/loan_reminders.py`. Calls `apply_overdue_extensions(loan_id=loan_id)` inside `try/except Exception`; on error `db.session.rollback()` and logs via `current_app.logger.exception`; never raises.

- [ ] **Step 1: Failing tests** (logged-in executive via test client; helper to log in by setting session or via `/auth/login`, builder's choice):
  - `test_view_loan_applies_interest`: overdue 11 days → GET `/loans/<id>` → 200 and DB `total_payable == 390000`.
  - `test_list_loans_catches_up_all`: two overdue loans → GET `/loans/` → both extended.
  - `test_repay_get_catches_up_before_balance_shown`.
  - `test_dashboard_catches_up`.
  - `test_frozen_loan_unchanged_on_view_list_dashboard`.
  - `test_catch_up_failure_does_not_500`: monkeypatch `apply_overdue_extensions` to raise → page 200, session usable afterwards.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** `catch_up_overdue_interest` and call it at the top of: `list_loans` (loan_id None), `view_loan` (`loan_id=id`, after the 404 and permission checks so unauthorised users don't trigger writes), `record_repayment` (`loan_id=id`, before the status check, both GET and POST), and both dashboard functions (loan_id None). After catching up, any already-fetched `loan` must be refreshed (`db.session.refresh(loan)` or fetch after the call).
- [ ] **Step 4: Run** → PASS; run all tests.
- [ ] **Step 5: Commit** `"Apply overdue interest on access, not only via the daily job"`.

---

### Task 3: Explain interest on the loan page

**Files:**
- Modify: `app/models/loan.py`, `app/templates/loans/view.html` (Due Date row near line 86-100, and a status block)
- Test: add to `tests/test_overdue_interest.py`

**Interfaces:**
- Produces: `Loan.next_charge_info(grace_days: int | None = None) -> dict | None`. Returns `None` unless status Active/Disbursed, balance > 0, has `due_date`. Else `{'date': due_date + (grace+1) days, 'amount': principal × rate/100, 'frozen': bool, 'extension_count': int}`. Grace defaults to `SystemSetting.get_setting('LOAN_EXTENSION_GRACE_DAYS', config default)`.

- [ ] **Step 1: Failing tests:** due in 3 days → date == due_date + 11 days, amount 30000, `extension_count` 0; frozen loan → `frozen True`; Completed → `None`; template test: GET view for overdue loan contains "Extended 1 time" and the next-charge date `dd/mm/YYYY`; frozen loan page contains "Interest frozen".
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement** the method and a template block under the Due Date row: "Extended N time(s)" when N>0; "Next 10% interest charge on <date> (+UGX x) if unpaid" (rate from `loan.interest_rate`, not literal) when not frozen; a warning line "Interest frozen since <date> — no further charges" when frozen. Change the overdue badge text to "N days overdue" only (keep) — counter reset after extension is explained by the "Extended" line.
- [ ] **Step 4: Run** → PASS. **Step 5: Commit** `"Show extension count and next interest charge on loan page"`.

---

### Task 4: Non-member loans and fee defaults

**Files:**
- Create: `migrations/add_loan_nonmember_and_extensions.py` (idempotent, `--auto` flag; adds `is_non_member BOOLEAN DEFAULT 0`, `non_member_name VARCHAR(100)`, `non_member_phone VARCHAR(20)`, `extension_count INTEGER DEFAULT 0` to `loans`, same structure as `add_loan_application_fee.py`)
- Modify: `app/models/loan.py`, `app/__init__.py`, `app/models/system.py`, `.env.example`, `app/routes/loans.py` (`apply`, `edit_loan`, `view_loan`), `app/templates/loans/apply.html`, `edit.html`, `view.html` (fee form `amount` default at ~line 724; borrower row)
- Test: `tests/test_nonmember_fee.py`

**Interfaces:**
- Produces: columns `Loan.is_non_member` (Boolean, default False), `non_member_name`, `non_member_phone`; `Loan.application_fee_default() -> int` returning the non-member amount if `is_non_member` else the member amount, read via `SystemSetting.get_setting('LOAN_APPLICATION_FEE_NON_MEMBER' | 'LOAN_APPLICATION_FEE_MEMBER', config default)`; template receives it as `fee_default`.

- [ ] **Step 1: Failing tests:**
  - `test_default_fee_member_is_20000`, `test_default_fee_non_member_is_40000`, `test_null_flag_treated_as_member` (NULL `is_non_member`).
  - `test_apply_with_non_member_flag_saves_fields` (executive POSTs `/loans/apply` with `is_non_member=on`, `non_member_name`, `non_member_phone`) and `test_non_member_blank_details_accepted`.
  - `test_fee_form_prefilled`: GET view of non-member loan contains `value="40000"` when no fee recorded yet; recorded fee shows recorded amount instead.
  - `test_fee_override_saved`: POST `/loans/<id>/application-fee` amount 35000 on a non-member loan → saved 35000; `test_fee_non_numeric_no_500` (amount `abc` → redirect with flash, not 500; this route already catches `InvalidOperation`).
  - `test_extension_does_not_change_fee`.
- [ ] **Step 2: Run** → FAIL.
- [ ] **Step 3: Implement.** Config/env/seed keys above (Integer, category Financial, defaults 20000/40000); model columns and `application_fee_default`; `apply`/`edit_loan` read `is_non_member = request.form.get('is_non_member') == 'on'` plus optional trimmed name/phone (store `None` when not non-member); apply/edit templates: checkbox "Borrower is a non-member" with name/phone inputs shown via small inline JS toggle; view page shows a "Non-member borrower: <name> <phone>" row and a badge; fee form `value="{{ loan.application_fee_amount or fee_default }}"`. Run the migration on a copy of the dev DB (`python migrations/add_loan_nonmember_and_extensions.py --auto`) and confirm it is idempotent (second run skips).
- [ ] **Step 4: Run** all tests → PASS. **Step 5: Commit** `"Support non-member loans with 40,000 vs 20,000 application fee"`.

---

### Task 5: Docs and deployment notes

**Files:** Modify `CLAUDE.md`, `docs/LOAN_REMINDER_SETUP.md` (or equivalent).

- [ ] **Step 1:** Update CLAUDE.md: overdue interest also applied by catch-up on access (list/view/repay/dashboards), cron remains recommended; non-member fields and fee settings; new migration to run on deploy (`migrations/add_loan_nonmember_and_extensions.py`, back up DB first); note that the live `SystemSetting` row for `LOAN_INTEREST_RATE` may still hold 5.00 on existing databases (seed only inserts missing keys) — check Admin settings; and that existing already-extended loans start with `extension_count` 0.
- [ ] **Step 2:** `pytest -q` all green; **Step 3: Commit** `"Document overdue catch-up and non-member loans"`.

---

## Self-review notes
- Spec coverage: catch-up (T1-2), display (T3), non-member + fees + settings + migration (T4), freeze tests (T1-2), stale 5% literals (T1 seed/docstring; T5 flags the live row), docs (T5).
- My calls beyond the spec (builder keep): `extension_count` column rather than parsing `recovery_notes`; catch-up placed after permission checks; dashboards included.
