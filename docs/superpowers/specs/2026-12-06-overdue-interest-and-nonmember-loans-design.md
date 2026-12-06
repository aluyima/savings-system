# Overdue interest reliability + non-member loans (short design)

## Intent
Overdue loans show "N days overdue" but their balance never grows, because interest
is only added by the `extend-overdue-loans` CLI job and no daily scheduler is
configured in production. Also, the loan application fee differs for non-members
(40,000 vs 20,000 for members) and the system has no notion of a non-member borrower.

## Rules (confirmed by the user)
- Interest 10%/month of principal (SystemSetting/.env authoritative).
- Each time a loan is more than LOAN_EXTENSION_GRACE_DAYS (10) past due: add one month's
  interest, repayment period +1, due date +1 month. Repeats, no cap. Not marked Defaulted.
- Application fee: 20,000 member / 40,000 non-member, once per loan, separate from
  repayment, never re-charged on extension.

## Goals
1. Interest applies whenever anyone looks, even if the scheduler is down.
2. Loan page explains the state: extension count, next charge date/amount, frozen status.
3. Non-member loans can be flagged; fee form pre-fills the right amount.
4. Freeze behaviour unchanged; verified by tests. Stale 5% literals fixed.

## Non-goals / anti-goals
- No on-the-fly (derived) interest; stored values stay the source of truth.
- No auto-Defaulted status. No new fee on extension.
- Must not double-charge if the catch-up and the cron job both run.

## Approaches considered
1. Scheduler only: fragile (already failed once; free PA = 1 task).
2. **Chosen: scheduler + idempotent catch-up on access** (loan list/view, dashboard,
   repayment recording). Safe to repeat because it only acts when due_date is >grace days past.
3. Derived interest: correct in theory, touches repayments/reports/freeze; too large.

## Design
- Catch-up: reuse `apply_overdue_extensions()` (optionally scoped to one loan);
  call from the listed routes, wrapped so a failure never breaks the page.
- Non-member: `Loan.is_non_member`, `non_member_name`, `non_member_phone` (migration
  script + model columns); checkbox + optional fields on the apply/edit form;
  `LOAN_APPLICATION_FEE_MEMBER` / `LOAN_APPLICATION_FEE_NON_MEMBER` settings (seeded in
  init defaults, .env.example, factory); fee form pre-fills, executive may override.
  Existing loans default to member.
- Display: extension count (from recovery_notes/period), next charge date =
  due_date + grace + 1 day, amount = principal x rate; frozen banner.
- Tests: 10-day boundary, multi-month catch-up, idempotency, freeze/unfreeze, fee default.

## Left to the builder
Exact template wording/layout; test framework setup if none exists.
