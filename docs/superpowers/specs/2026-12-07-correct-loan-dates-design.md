# Correcting wrongly entered approval / disbursement dates (short design, Option A approved 2026-12-07)

## Intent
A SuperAdmin must be able to fix an approval or disbursement date entered wrongly.
Correcting the disbursement date recalculates the loan from the corrected date.

## Rules
- SuperAdmin only; reason (>= 5 chars) required; audit-logged with old/new dates; written to
  `recovery_notes`; borrower + executives notified.
- Approval date: any loan with an approval date. Must satisfy application <= approval <=
  disbursement (if disbursed), not in the future.
- Disbursement date: Active / Disbursed / Completed loans only, and not while interest is frozen.
  Must satisfy approval <= disbursement <= earliest recorded payment, not in the future.
- Option A recalculation on a corrected disbursement date: base period = period - extension_count;
  total_payable = principal x (1 + rate x base period); due_date = new date + base period;
  extension_count = 0; balance/status recomputed from existing repayments (payments stay);
  then the normal overdue rule is applied again from the new due date.

## Non-goals
Editing guarantor approval dates; editing payment dates; Defaulted/Rejected loans.
