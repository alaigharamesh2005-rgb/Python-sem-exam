# Leave Manager

A small web app where employees apply for leave and a manager approves or rejects it.
The leave rules (Sundays, overlaps, balance, lockout) are applied automatically.

Built with **Python + Flask + SQLite + HTML/CSS**. No JavaScript frameworks, no Node.js.

---

## How to run

**1. Extract** `leave_manager.zip` (right-click > Extract All, or `unzip leave_manager.zip`).

**2. Open a terminal inside the `leave_manager` folder.**

**3. (Recommended) create a virtual environment**

| | Windows | macOS / Linux |
|---|---|---|
| Create | `python -m venv venv` | `python3 -m venv venv` |
| Activate | `venv\Scripts\activate` | `source venv/bin/activate` |

**4. Install the dependency**
```
pip install -r requirements.txt
```

**5. Start the app**
```
python app.py
```

**6. Open** http://127.0.0.1:5000 in your browser.

The database file `leave_manager.db` is created automatically on first run, with demo users.
To reset everything, stop the app and delete `leave_manager.db`.

**Run the tests (optional):** `python tests.py`  (21 tests, about 10 seconds)

### Demo accounts

| Role | Username | Password |
|---|---|---|
| Manager | `manager` | `manager123` |
| Employee | `alice` | `alice123` |
| Employee | `bob` | `bob123` |
| Employee | `carol` | `carol123` |
| Employee | `deva` | `deva123` |


### Quick demo script
1. Log in as `alice`, click **Apply for leave**, pick a Friday to the next Tuesday. It saves as 4 days (Sunday skipped).
2. Try applying again for overlapping dates. You get an overlap error.
3. Log out, log in as `manager`. Alice's request is under **Pending requests** with her name and days. Click **Approve**.
4. Log in as `alice` again. The balance is now 8 and the status is Approved.
5. Try 3 wrong passwords for `bob`. The account locks. The manager can unlock it under **Team balances**.

---

## How the files connect

```
leave_manager/
├── app.py            Routes (URLs). Receives requests, calls helpers and database, renders templates.
├── helpers.py        Rules with no database: Sunday counting, overlap check, form validation, login decorators.
├── database.py       SQLite schema, sample data, and every SQL query.
├── templates/        HTML pages (Jinja2). No business logic.
│   ├── base.html             Shared layout, navigation, flash messages
│   ├── login.html
│   ├── employee_dashboard.html
│   ├── apply.html
│   ├── manager_dashboard.html
│   └── error.html
├── static/style.css  All styling
├── tests.py          Automated tests
├── requirements.txt
└── README.md
```

Request flow: **browser > app.py route > helpers.py (rules) + database.py (data) > template > browser**

| Requirement | Where it is implemented |
|---|---|
| Login, error, 3-attempt lock | `app.py: authenticate()`, `database.py: record_failed_login()` |
| Pages only for logged-in users | `helpers.py: login_required` |
| Manager cannot apply | `helpers.py: employee_required` (server) and no Apply link in the manager's menu (UI) |
| From date not in past, To not before From | `helpers.py: validate_leave_request()` |
| No overlap with Pending or Approved | `helpers.py: ranges_overlap()`, `database.py: get_active_ranges()` |
| Sundays not counted | `helpers.py: count_leave_days()` |
| Approval blocked if days exceed balance, balance reduced | `database.py: approve_request()` |
| Dashboards | `employee_dashboard.html`, `manager_dashboard.html` |

### Decisions where the problem statement was silent
- A locked account stays locked until the manager unlocks it (button on the manager dashboard).
- A request that contains only Sundays (0 leave days) is refused.
- If a request is bigger than the employee's balance, it can still be sent (with a warning). The hard block is at approval time, as required.
- Extras beyond the brief: CSRF protection on every form, hashed passwords, and a Back-button cache block after logout.

### Not tested
- The visual layout was not checked in a real browser or on a phone. The CSS is responsive by design, but please look at it once.
- Only Flask's test client and a short HTTP smoke test were used. The app was run with Python 3.12 and Flask 3.1.

---

# Project write-up (for the submission)

## 1. Project introduction
Leave Manager is a web application for managing employee leave inside a small company. Employees request leave online, the manager decides, and the system enforces the company's rules automatically.

## 2. Problem statement
A company needs a simple application where employees and a manager log in, employees apply for leave, the manager approves or rejects it, and rules such as Sundays being excluded, balance limits and overlapping dates are applied by the system.

## 3. Objectives
- Provide secure login with a 3-attempt lockout and session control.
- Give every employee a leave balance (12 days) and a visible request history.
- Validate every application (dates, order, overlap) before it is saved.
- Let the manager approve or reject, with the balance enforced automatically.
- Keep the code clean, commented, and with templates separate from Python logic.

## 4. Proposed solution
A Flask web app with a SQLite database. Business rules live in one helper module so they cannot be bypassed by the interface, and the manager sees only the decision: approve or reject. The app counts leave days (skipping Sundays), blocks overlaps, and checks the balance again at approval time.

## 5. Technology stack
| Layer | Technology |
|---|---|
| Backend | Python 3, Flask |
| Database | SQLite (built into Python) |
| Templates | Jinja2 |
| Frontend | HTML5, CSS3 (no JavaScript frameworks) |
| Security | Werkzeug password hashing, Flask sessions, CSRF tokens |
| Testing | unittest and Flask test client |

## 6. Main features
1. Login with error messages, 3-attempt lockout and manager unlock.
2. Protected pages and role-based access (employee and manager).
3. Employee dashboard with a balance meter and a colour-coded request history.
4. Leave application with full validation and an automatic day count that skips Sundays.
5. Manager dashboard with pending requests, approve/reject, and a balance check at approval.

## 7. System workflow
1. User logs in. Wrong details give an error and the failed-attempt counter goes up. At 3 failures the account locks.
2. Employee sees the balance and history, and opens the Apply form.
3. The server validates the dates, counts non-Sunday days and checks for overlap. The request is saved as Pending.
4. The manager sees the pending list with employee name and days.
5. Reject: status becomes Rejected, balance unchanged. Approve: if days exceed the balance it is blocked, otherwise the status becomes Approved and the balance is reduced.
6. The employee sees the updated balance and status. Logout ends the session.

## 8. Advantages
- Rules are enforced by the system, so there is no manual counting or calculation mistakes.
- Clear history for employees and managers.
- Light and fast: one folder, one dependency, no database server to install.
- Secure basics: hashed passwords, CSRF protection, server-side role checks.
- Easy to read and extend because logic, data and presentation are separate.

## 9. Future scope
- Public holidays calendar and different leave types (sick, casual, paid).
- Email or SMS notifications when a request is decided.
- Employee cancellation of pending requests, and manager comments on decisions.
- Team calendar view and CSV/PDF reports.
- Multiple managers and departments, and yearly balance reset.
- Time-based lockout and password-change page.

## 10. Conclusion
Leave Manager meets every requirement in the problem statement with a small, readable Python codebase. It removes manual calculation, prevents conflicting leave, and gives both employees and managers a clear view of leave status, and it is ready to extend with notifications, holidays and reports.
