"""SQLite access: schema, sample data and every query used by the app."""
import sqlite3

from flask import current_app, g
from werkzeug.security import generate_password_hash

from helpers import count_leave_days, parse_date

STARTING_BALANCE = 12

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    username        TEXT    NOT NULL UNIQUE,
    password_hash   TEXT    NOT NULL,
    full_name       TEXT    NOT NULL,
    role            TEXT    NOT NULL CHECK (role IN ('employee', 'manager')),
    balance         INTEGER NOT NULL DEFAULT 12,
    failed_attempts INTEGER NOT NULL DEFAULT 0,
    is_locked       INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS leave_requests (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id    INTEGER NOT NULL REFERENCES users(id),
    from_date  TEXT    NOT NULL,
    to_date    TEXT    NOT NULL,
    days       INTEGER NOT NULL,
    reason     TEXT    NOT NULL,
    status     TEXT    NOT NULL DEFAULT 'Pending'
               CHECK (status IN ('Pending', 'Approved', 'Rejected')),
    applied_on TEXT    NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""

SAMPLE_USERS = [
    # username, password, full name, role
    ("manager", "manager123", "Meera Nair", "manager"),
    ("alice", "alice123", "Alice Fernandes", "employee"),
    ("bob", "bob123", "Bob Kulkarni", "employee"),
    ("carol", "carol123", "Carol D'Souza", "employee"),
    ("dave", "dave123", "Dave Pinto", "employee")
]


# ------------------------------------------------------------- connection
def get_db():
    """Return this request's database connection (opened on first use)."""
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DATABASE"])
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(_error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db(with_sample_data=True):
    """Create the tables, and add the demo users the first time."""
    db = get_db()
    db.executescript(SCHEMA)
    if with_sample_data and db.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0:
        for username, password, full_name, role in SAMPLE_USERS:
            db.execute(
                "INSERT INTO users (username, password_hash, full_name, role, balance) "
                "VALUES (?, ?, ?, ?, ?)",
                (username, generate_password_hash(password), full_name, role,
                 STARTING_BALANCE),
            )
    db.commit()


# ------------------------------------------------------------------ users
def get_user_by_id(user_id):
    return get_db().execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def get_user_by_username(username):
    return get_db().execute(
        "SELECT * FROM users WHERE username = ?", (username,)
    ).fetchone()


def record_failed_login(user_id, max_attempts):
    """Add one failed attempt and lock the account when the limit is reached.

    Returns the new number of failed attempts.
    """
    db = get_db()
    db.execute("UPDATE users SET failed_attempts = failed_attempts + 1 WHERE id = ?",
               (user_id,))
    db.execute("UPDATE users SET is_locked = 1 WHERE id = ? AND failed_attempts >= ?",
               (user_id, max_attempts))
    db.commit()
    return get_user_by_id(user_id)["failed_attempts"]


def reset_failed_logins(user_id):
    """Clear the failed-attempt counter after a successful login."""
    db = get_db()
    db.execute("UPDATE users SET failed_attempts = 0 WHERE id = ?", (user_id,))
    db.commit()


def unlock_user(user_id):
    """Manager action: unlock an account and clear its failed attempts."""
    db = get_db()
    db.execute("UPDATE users SET is_locked = 0, failed_attempts = 0 WHERE id = ?",
               (user_id,))
    db.commit()


def get_all_employees():
    return get_db().execute(
        "SELECT * FROM users WHERE role = 'employee' ORDER BY full_name"
    ).fetchall()


# --------------------------------------------------------- leave requests
def get_requests_for_user(user_id):
    return get_db().execute(
        "SELECT * FROM leave_requests WHERE user_id = ? ORDER BY from_date DESC, id DESC",
        (user_id,),
    ).fetchall()


def get_active_ranges(user_id):
    """(from, to) dates of the user's Pending and Approved leaves."""
    rows = get_db().execute(
        "SELECT from_date, to_date FROM leave_requests "
        "WHERE user_id = ? AND status IN ('Pending', 'Approved')",
        (user_id,),
    ).fetchall()
    return [(parse_date(r["from_date"]), parse_date(r["to_date"])) for r in rows]


def create_leave_request(user_id, from_date, to_date, days, reason):
    db = get_db()
    db.execute(
        "INSERT INTO leave_requests (user_id, from_date, to_date, days, reason, status) "
        "VALUES (?, ?, ?, ?, ?, 'Pending')",
        (user_id, from_date.isoformat(), to_date.isoformat(), days, reason),
    )
    db.commit()


def get_pending_requests():
    return get_db().execute(
        "SELECT r.*, u.full_name, u.balance FROM leave_requests r "
        "JOIN users u ON u.id = r.user_id "
        "WHERE r.status = 'Pending' ORDER BY r.from_date, r.id"
    ).fetchall()


def get_recent_decisions(limit=8):
    return get_db().execute(
        "SELECT r.*, u.full_name FROM leave_requests r "
        "JOIN users u ON u.id = r.user_id "
        "WHERE r.status != 'Pending' ORDER BY r.id DESC LIMIT ?",
        (limit,),
    ).fetchall()


def approve_request(request_id):
    """Approve a Pending request and deduct its days from the balance.

    The balance is checked here, at approval time, because other leaves may
    have been approved since the employee applied.
    Returns (success, message).
    """
    db = get_db()
    db.execute("BEGIN IMMEDIATE")  # lock the database so two approvals cannot race
    try:
        req = db.execute("SELECT * FROM leave_requests WHERE id = ?",
                         (request_id,)).fetchone()
        if req is None:
            db.rollback()
            return False, "That request does not exist."
        if req["status"] != "Pending":
            db.rollback()
            return False, f"That request is already {req['status']}."

        employee = db.execute("SELECT * FROM users WHERE id = ?",
                              (req["user_id"],)).fetchone()
        days = count_leave_days(parse_date(req["from_date"]), parse_date(req["to_date"]))

        if days > employee["balance"]:
            db.rollback()
            return False, (f"Cannot approve: {employee['full_name']} has "
                           f"{employee['balance']} day(s) left but this request "
                           f"needs {days}.")

        db.execute("UPDATE users SET balance = balance - ? WHERE id = ?",
                   (days, employee["id"]))
        db.execute("UPDATE leave_requests SET status = 'Approved', days = ? WHERE id = ?",
                   (days, request_id))
        db.commit()
        return True, (f"Approved {days} day(s) for {employee['full_name']}. "
                      f"New balance: {employee['balance'] - days}.")
    except Exception:
        db.rollback()
        raise


def reject_request(request_id):
    """Reject a Pending request. Returns (success, message)."""
    db = get_db()
    req = db.execute("SELECT * FROM leave_requests WHERE id = ?", (request_id,)).fetchone()
    if req is None:
        return False, "That request does not exist."
    if req["status"] != "Pending":
        return False, f"That request is already {req['status']}."
    db.execute("UPDATE leave_requests SET status = 'Rejected' WHERE id = ?", (request_id,))
    db.commit()
    return True, "Request rejected. The balance is unchanged."
