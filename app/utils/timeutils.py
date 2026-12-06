"""
Time helpers - the system runs on East Africa Time (Africa/Kampala, UTC+3, no DST).

The server (e.g. PythonAnywhere) runs on UTC, so ``date.today()`` flips to the next
day at 03:00 Kampala time and a loan's "days overdue" would be off by a day for
three hours each morning. Use these helpers for every business date/time instead.
"""
from datetime import datetime

import pytz

KAMPALA = pytz.timezone('Africa/Kampala')


def _utc_now():
    """Current UTC time as a naive datetime (a seam tests can patch)."""
    return datetime.utcnow()


def now_kampala():
    """Current Kampala wall-clock time as a naive datetime."""
    return pytz.utc.localize(_utc_now()).astimezone(KAMPALA).replace(tzinfo=None)


def today_kampala():
    """Today's date in Kampala."""
    return now_kampala().date()


def utc_to_kampala_date(dt):
    """Kampala calendar date of a naive UTC datetime (e.g. a ``created_at`` column)."""
    return pytz.utc.localize(dt).astimezone(KAMPALA).date()
