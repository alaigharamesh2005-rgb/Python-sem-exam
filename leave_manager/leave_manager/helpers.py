"""Pure helper functions: date rules, validation and access-control decorators.

Nothing here talks to the database, so the rules are easy to test on their own.
"""
from datetime import date, datetime, timedelta
from functools import wraps

from flask import flash, g, redirect, url_for

DATE_FORMAT = "%Y-%m-%d"
SUNDAY = 6  # datetime.weekday(): Monday = 0 ... Sunday = 6
MAX_REASON_LENGTH = 300


# ---------------------------------------------------------------- date rules
def parse_date(text):
    """Convert 'YYYY-MM-DD' text into a date. Return None if it is invalid."""
    try:
        return datetime.strptime((text or "").strip(), DATE_FORMAT).date()
    except ValueError:
        return None


def count_leave_days(start, end):
    """Count the days from start to end (inclusive), skipping Sundays."""
    days = 0
    current = start
    while current <= end:
        if current.weekday() != SUNDAY:
            days += 1
        current += timedelta(days=1)
    return days


def ranges_overlap(start_a, end_a, start_b, end_b):
    """Two date ranges overlap when each one starts before the other ends."""
    return start_a <= end_b and end_a >= start_b


def validate_leave_request(from_text, to_text, reason, active_ranges, today=None):
    """Check a leave application against the company rules.

    active_ranges: (from_date, to_date) pairs of the employee's Pending and
    Approved leaves.
    Returns (errors, from_date, to_date, days). The request is valid only
    when `errors` is empty.
    """
    today = today or date.today()
    errors = []

    from_date = parse_date(from_text)
    to_date = parse_date(to_text)
    reason = (reason or "").strip()

    if from_date is None:
        errors.append("Enter a valid From date.")
    if to_date is None:
        errors.append("Enter a valid To date.")
    if not reason:
        errors.append("Enter a reason for the leave.")
    elif len(reason) > MAX_REASON_LENGTH:
        errors.append(f"Reason must be {MAX_REASON_LENGTH} characters or fewer.")
    if errors:
        return errors, from_date, to_date, 0

    if from_date < today:
        errors.append("The From date cannot be in the past.")
    if to_date < from_date:
        errors.append("The To date cannot be before the From date.")
    if errors:
        return errors, from_date, to_date, 0

    days = count_leave_days(from_date, to_date)
    if days == 0:
        errors.append("These dates only include Sundays, so no leave is needed.")

    for old_from, old_to in active_ranges:
        if ranges_overlap(from_date, to_date, old_from, old_to):
            errors.append(
                f"These dates overlap an existing leave "
                f"({old_from:%d %b %Y} to {old_to:%d %b %Y})."
            )
            break

    return errors, from_date, to_date, days


# ------------------------------------------------------- access-control tools
def login_required(view):
    """Send anyone who is not logged in to the login page."""
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            flash("Please log in to continue.", "error")
            return redirect(url_for("login"))
        return view(*args, **kwargs)
    return wrapped


def role_required(role, message):
    """Build a decorator that only lets users with `role` through."""
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapped(*args, **kwargs):
            if g.user["role"] != role:
                flash(message, "error")
                return redirect(url_for("dashboard"))
            return view(*args, **kwargs)
        return wrapped
    return decorator


manager_required = role_required("manager", "Only the manager can open that page.")
employee_required = role_required("employee", "Managers cannot apply for leave.")
