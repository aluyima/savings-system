"""
Database Migration: Add non-member borrower and extension-count fields to Loans Table

Adds columns that flag a loan as being for a non-member (the applicant is still a
real member) and count the overdue auto-extensions already applied to a loan.

Columns added:
    is_non_member     BOOLEAN  (default 0)
    non_member_name   VARCHAR(100)
    non_member_phone  VARCHAR(20)
    extension_count   INTEGER  (default 0; back-filled from recovery_notes)

Usage:
    python migrations/add_loan_nonmember_and_extensions.py --auto   # Run without confirmation
    python migrations/add_loan_nonmember_and_extensions.py          # Interactive mode

Safe to run multiple times (idempotent - skips columns that already exist).
"""
import sys
import os

# Add parent directory to path
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from app import create_app, db
from sqlalchemy import text

# column name -> SQLite column definition
NEW_COLUMNS = [
    ('is_non_member', 'BOOLEAN DEFAULT 0'),
    ('non_member_name', 'VARCHAR(100)'),
    ('non_member_phone', 'VARCHAR(20)'),
    ('extension_count', 'INTEGER DEFAULT 0'),
]


def migrate(auto_confirm=False):
    """Add non-member and extension-count columns to the loans table"""
    app = create_app()

    with app.app_context():
        print("=" * 60)
        print("LOAN NON-MEMBER / EXTENSION COUNT MIGRATION")
        print("=" * 60)
        print("\nThis migration will add the following columns to 'loans':")
        for name, coltype in NEW_COLUMNS:
            print(f"  - {name} ({coltype})")
        print("\nThis is SAFE to run multiple times (idempotent)")
        print("=" * 60)

        if not auto_confirm:
            response = input("\nProceed with migration? (yes/no): ").strip().lower()
            if response != 'yes':
                print("Migration cancelled.")
                return
        else:
            print("\nRunning in auto-confirm mode...")

        try:
            result = db.session.execute(text("PRAGMA table_info(loans)"))
            existing = {row[1] for row in result.fetchall()}

            added = 0
            for name, coltype in NEW_COLUMNS:
                if name in existing:
                    print(f"✓ Column '{name}' already exists. Skipping.")
                    continue
                print(f"→ Adding '{name}'...")
                db.session.execute(text(f"ALTER TABLE loans ADD COLUMN {name} {coltype}"))
                added += 1

            # Back-fill extension_count for loans extended before the column existed,
            # by reading the "Auto-extended N month(s)" lines in recovery_notes.
            from app.utils.loan_reminders import count_extensions_in_notes
            rows = db.session.execute(text(
                "SELECT id, recovery_notes FROM loans "
                "WHERE recovery_notes LIKE '%Auto-extended%' "
                "AND (extension_count IS NULL OR extension_count = 0)")).fetchall()
            for loan_id, notes in rows:
                db.session.execute(
                    text("UPDATE loans SET extension_count = :n WHERE id = :id"),
                    {'n': count_extensions_in_notes(notes), 'id': loan_id})
            print(f"→ Back-filled extension_count for {len(rows)} loan(s)")

            db.session.commit()

            print("\n" + "=" * 60)
            print(f"MIGRATION COMPLETED SUCCESSFULLY! ({added} column(s) added)")
            print("=" * 60)

        except Exception as e:
            db.session.rollback()
            print(f"\n✗ Error during migration: {str(e)}")
            print("Migration failed. Database rolled back.")
            raise


if __name__ == '__main__':
    auto_confirm = '--auto' in sys.argv or '-y' in sys.argv
    migrate(auto_confirm=auto_confirm)
