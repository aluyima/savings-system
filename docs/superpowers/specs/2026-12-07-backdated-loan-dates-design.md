# Backdated loan approval/disbursement dates (short design, approved 2026-12-07)

## Intent
Some loans are entered late. Approval and disbursement must carry their real dates, and
interest for the time already elapsed must be charged automatically when the loan is
entered; past repayments are then entered with Record Payment.

## Rules
- Approval date field on the approve form (default today, Kampala). Disbursement date
  already editable. Repayment date already editable.
- Date chain (same day allowed at every step): application date <= approval date <=
  disbursement date <= payment date; none later than today (Kampala).
- On disbursement, run the overdue-interest rule for that loan immediately and report it in
  the confirmation message (no separate backdating calculation; same 10-day-grace monthly rule).
- A backdated approval/disbursement is written to the AuditLog with the entered date and the
  actual entry date.

## Non-goals
Backdating guarantor approval dates; changing the interest rule; editing dates after the fact.

## Approach
One way: reuse `apply_overdue_extensions(loan_id=...)`. A separate backdating calculation would
duplicate the rule.
