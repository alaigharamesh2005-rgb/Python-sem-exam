"""Automated tests for the Leave Manager rules.  Run with:  python tests.py"""
import os
import re
import tempfile
import unittest
from datetime import date, timedelta

from app import create_app
from helpers import count_leave_days, ranges_overlap, validate_leave_request


def next_weekday(weekday, after=None):
    """First date strictly after `after` (default today) that falls on `weekday` (Mon=0)."""
    day = (after or date.today()) + timedelta(days=1)
    while day.weekday() != weekday:
        day += timedelta(days=1)
    return day


class RuleTests(unittest.TestCase):
    """Pure functions: Sunday counting, overlap and form validation."""

    def test_sundays_are_not_counted(self):
        friday = next_weekday(4)
        self.assertEqual(count_leave_days(friday, friday + timedelta(days=4)), 4)  # Fri..Tue

    def test_only_sunday_is_zero_days(self):
        sunday = next_weekday(6)
        self.assertEqual(count_leave_days(sunday, sunday), 0)

    def test_overlap_detection(self):
        d = date(2030, 1, 10)
        self.assertTrue(ranges_overlap(d, d + timedelta(5), d + timedelta(5), d + timedelta(8)))
        self.assertFalse(ranges_overlap(d, d + timedelta(2), d + timedelta(3), d + timedelta(8)))

    def test_validation_rules(self):
        today = date.today()
        tomorrow = (today + timedelta(1)).isoformat()
        yesterday = (today - timedelta(1)).isoformat()
        self.assertTrue(validate_leave_request(yesterday, tomorrow, "x", [])[0])   # past
        self.assertTrue(validate_leave_request(tomorrow, yesterday, "x", [])[0])   # reversed
        self.assertTrue(validate_leave_request("", tomorrow, "x", [])[0])          # empty
        self.assertTrue(validate_leave_request("abc", tomorrow, "x", [])[0])       # garbage
        self.assertTrue(validate_leave_request(tomorrow, tomorrow, "  ", [])[0])   # no reason
        self.assertTrue(validate_leave_request(tomorrow, tomorrow, "x" * 301, [])[0])
        today_ok = validate_leave_request(today.isoformat(), today.isoformat(), "x", [])
        if today.weekday() != 6:
            self.assertEqual(today_ok[0], [])  # today is allowed


class AppTests(unittest.TestCase):
    """End-to-end tests through the Flask test client with a throwaway database."""

    def setUp(self):
        fd, self.db_path = tempfile.mkstemp(suffix=".db")
        os.close(fd)
        os.remove(self.db_path)  # let the app create a fresh one
        self.app = create_app({"DATABASE": self.db_path, "TESTING": True,
                               "SECRET_KEY": "test"})
        self.client = self.app.test_client()

    def tearDown(self):
        if os.path.exists(self.db_path):
            os.remove(self.db_path)

    # -- helpers
    def token(self, url="/login"):
        html = self.client.get(url, follow_redirects=True).get_data(as_text=True)
        match = re.search(r'name="csrf_token" value="([0-9a-f]+)"', html)
        return match.group(1)

    def post(self, url, data=None, follow=True):
        data = dict(data or {})
        data["csrf_token"] = self.token()
        return self.client.post(url, data=data, follow_redirects=follow)

    def login(self, username, password):
        return self.post("/login", {"username": username, "password": password})

    def logout(self):
        return self.post("/logout")

    def apply(self, start, end, reason="Family event"):
        return self.post("/apply", {"from_date": start.isoformat(),
                                    "to_date": end.isoformat(), "reason": reason})

    def text(self, response):
        return response.get_data(as_text=True)

    # -- 1. login and session
    def test_wrong_password_shows_error(self):
        page = self.text(self.login("alice", "nope"))
        self.assertIn("Wrong username or password", page)
        self.assertIn("2 attempt(s) left", page)

    def test_account_locks_after_three_failures_even_with_right_password(self):
        self.login("bob", "bad1")
        self.login("bob", "bad2")
        self.assertIn("now locked", self.text(self.login("bob", "bad3")))
        page = self.text(self.login("bob", "bob123"))
        self.assertIn("locked", page)
        self.assertNotIn("My leave", page)

    def test_successful_login_resets_counter(self):
        self.login("alice", "bad")
        self.login("alice", "alice123")
        self.logout()
        self.login("alice", "bad")
        self.login("alice", "bad")
        self.assertNotIn("now locked", self.text(self.login("alice", "alice123")))

    def test_pages_need_login(self):
        for url in ("/employee", "/manager", "/apply", "/dashboard"):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302, url)
            self.assertIn("/login", response.headers["Location"])

    def test_logout_ends_session(self):
        self.login("alice", "alice123")
        self.logout()
        self.assertEqual(self.client.get("/employee").status_code, 302)

    def test_post_without_csrf_token_is_rejected(self):
        response = self.client.post("/login", data={"username": "alice", "password": "alice123"})
        self.assertEqual(response.status_code, 400)

    # -- 2. balance and 5. dashboards
    def test_employee_dashboard_shows_balance_and_empty_history(self):
        page = self.text(self.login("alice", "alice123"))
        self.assertIn("12", page)
        self.assertIn("No leave requests yet", page)

    def test_manager_cannot_apply_and_cannot_see_employee_pages(self):
        self.login("manager", "manager123")
        self.assertIn("Managers cannot apply", self.text(self.client.get("/apply", follow_redirects=True)))
        response = self.post("/apply", {"from_date": "2099-01-01", "to_date": "2099-01-02", "reason": "x"})
        self.assertIn("Managers cannot apply", self.text(response))
        page = self.text(self.client.get("/manager"))
        self.assertNotIn("Apply for leave", page)

    def test_employee_cannot_open_manager_pages(self):
        self.login("alice", "alice123")
        self.assertEqual(self.client.get("/manager").status_code, 302)
        self.assertIn("Only the manager", self.text(self.client.get("/manager", follow_redirects=True)))
        self.assertIn("Only the manager", self.text(self.post("/manager/request/1/approve")))

    # -- 3. applying
    def test_apply_creates_pending_request_and_shows_in_history(self):
        self.login("alice", "alice123")
        monday = next_weekday(0)
        page = self.text(self.apply(monday, monday + timedelta(days=1)))
        self.assertIn("Leave request for 2 day(s) sent", page)
        self.assertIn("Pending", page)

    def test_apply_rejects_past_and_reversed_dates(self):
        self.login("alice", "alice123")
        today = date.today()
        self.assertIn("cannot be in the past", self.text(self.apply(today - timedelta(1), today + timedelta(1))))
        later = next_weekday(1)
        self.assertIn("cannot be before the From date", self.text(self.apply(later, later - timedelta(1))))

    def test_overlap_blocked_for_pending_and_allowed_after_rejection(self):
        self.login("alice", "alice123")
        monday = next_weekday(0)
        self.apply(monday, monday + timedelta(days=2))
        self.assertIn("overlap", self.text(self.apply(monday + timedelta(1), monday + timedelta(3))))
        self.logout()
        self.login("manager", "manager123")
        self.post("/manager/request/1/reject")
        self.logout()
        self.login("alice", "alice123")
        self.assertIn("sent to the manager", self.text(self.apply(monday + timedelta(1), monday + timedelta(3))))

    def test_sunday_only_request_blocked(self):
        self.login("alice", "alice123")
        sunday = next_weekday(6)
        self.assertIn("only include Sundays", self.text(self.apply(sunday, sunday)))

    # -- 4. approval and balance
    def test_approve_reduces_balance_and_skips_sundays(self):
        self.login("alice", "alice123")
        friday = next_weekday(4)
        self.apply(friday, friday + timedelta(days=4))  # Fri-Tue = 4 days
        self.logout()
        self.login("manager", "manager123")
        dash = self.text(self.client.get("/manager"))
        self.assertIn("Alice Fernandes", dash)
        page = self.text(self.post("/manager/request/1/approve"))
        self.assertIn("Approved 4 day(s)", page)
        self.logout()
        page = self.text(self.login("alice", "alice123"))
        self.assertIn("8", page)
        self.assertIn("Approved", page)

    def test_approval_blocked_when_days_exceed_balance(self):
        self.login("alice", "alice123")
        start = next_weekday(0)
        self.apply(start, start + timedelta(days=15))  # 14 days incl. 2 Sundays ... > 12
        self.logout()
        self.login("manager", "manager123")
        page = self.text(self.post("/manager/request/1/approve"))
        self.assertIn("Cannot approve", page)
        self.logout()
        self.assertIn("12", self.text(self.login("alice", "alice123")))  # balance untouched

    def test_cannot_decide_twice(self):
        self.login("alice", "alice123")
        monday = next_weekday(0)
        self.apply(monday, monday)
        self.logout()
        self.login("manager", "manager123")
        self.post("/manager/request/1/approve")
        self.assertIn("already Approved", self.text(self.post("/manager/request/1/approve")))
        self.assertIn("already Approved", self.text(self.post("/manager/request/1/reject")))

    def test_manager_can_unlock_account(self):
        for _ in range(3):
            self.login("carol", "bad")
        self.login("manager", "manager123")
        self.assertIn("Locked", self.text(self.client.get("/manager")))
        self.post("/manager/unlock/4")
        self.logout()
        self.assertIn("My leave", self.text(self.login("carol", "carol123")))


if __name__ == "__main__":
    unittest.main(verbosity=2)
