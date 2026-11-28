"""Leave Manager - Flask routes.

Run with:  python app.py   then open http://127.0.0.1:5000
"""
import os
import secrets
from datetime import date

from flask import (Flask, abort, flash, g, redirect, render_template, request,
                   session, url_for)
from werkzeug.security import check_password_hash

import database as db
from helpers import (employee_required, login_required, manager_required,
                     parse_date, validate_leave_request)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def create_app(test_config=None):
    app = Flask(__name__)
    app.config.update(
        SECRET_KEY=os.environ.get("SECRET_KEY", "dev-only-change-me"),
        DATABASE=os.path.join(BASE_DIR, "leave_manager.db"),
        MAX_FAILED_ATTEMPTS=3,
        ANNUAL_LEAVE=db.STARTING_BALANCE,
    )
    if test_config:
        app.config.update(test_config)

    app.teardown_appcontext(db.close_db)
    with app.app_context():
        db.init_db()

    register_hooks(app)
    register_routes(app)
    return app


# ------------------------------------------------------------------ hooks
def register_hooks(app):
    @app.before_request
    def load_logged_in_user():
        """Make the current user available as g.user on every request."""
        user_id = session.get("user_id")
        g.user = db.get_user_by_id(user_id) if user_id else None
        if user_id and g.user is None:
            session.clear()

    @app.before_request
    def check_csrf_token():
        """Reject any form post that does not carry this session's token."""
        if request.method == "POST":
            sent = request.form.get("csrf_token", "")
            expected = session.get("csrf_token", "")
            if not expected or not secrets.compare_digest(sent, expected):
                abort(400, "Your form expired. Go back, refresh the page and try again.")

    @app.context_processor
    def inject_template_helpers():
        def csrf_token():
            if "csrf_token" not in session:
                session["csrf_token"] = secrets.token_hex(16)
            return session["csrf_token"]
        return {"csrf_token": csrf_token, "annual_leave": app.config["ANNUAL_LEAVE"]}

    @app.template_filter("pretty_date")
    def pretty_date(value):
        parsed = parse_date(value)
        return parsed.strftime("%a, %d %b %Y") if parsed else value

    @app.after_request
    def stop_caching(response):
        """Stops the Back button from showing private pages after logout."""
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.errorhandler(400)
    def bad_request(error):
        return render_template("error.html", code=400, message=error.description), 400

    @app.errorhandler(404)
    def not_found(_error):
        return render_template("error.html", code=404,
                               message="That page does not exist."), 404


# ----------------------------------------------------------------- routes
def register_routes(app):
    max_attempts = app.config["MAX_FAILED_ATTEMPTS"]

    @app.route("/")
    def index():
        return redirect(url_for("dashboard"))

    # ---- login / logout
    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.user:
            return redirect(url_for("dashboard"))
        if request.method == "POST":
            username = request.form.get("username", "").strip()
            password = request.form.get("password", "")
            error = authenticate(username, password)
            if error is None:
                user = db.get_user_by_username(username)
                session.clear()  # fresh session after login
                session["user_id"] = user["id"]
                return redirect(url_for("dashboard"))
            flash(error, "error")
        return render_template("login.html")

    def authenticate(username, password):
        """Return an error message, or None when the login is allowed."""
        if not username or not password:
            return "Enter both username and password."
        user = db.get_user_by_username(username)
        if user is None:
            return "Wrong username or password."
        if user["is_locked"]:
            return "This account is locked after 3 failed attempts. Ask the manager to unlock it."
        if check_password_hash(user["password_hash"], password):
            db.reset_failed_logins(user["id"])
            return None
        attempts = db.record_failed_login(user["id"], max_attempts)
        if attempts >= max_attempts:
            return "Wrong password. Your account is now locked. Ask the manager to unlock it."
        left = max_attempts - attempts
        return f"Wrong username or password. {left} attempt(s) left before the account locks."

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "success")
        return redirect(url_for("login"))

    # ---- dashboards
    @app.route("/dashboard")
    @login_required
    def dashboard():
        if g.user["role"] == "manager":
            return redirect(url_for("manager_dashboard"))
        return redirect(url_for("employee_dashboard"))

    @app.route("/employee")
    @employee_required
    def employee_dashboard():
        requests_list = db.get_requests_for_user(g.user["id"])
        return render_template("employee_dashboard.html", leave_requests=requests_list)

    @app.route("/manager")
    @manager_required
    def manager_dashboard():
        return render_template(
            "manager_dashboard.html",
            pending=db.get_pending_requests(),
            decisions=db.get_recent_decisions(),
            employees=db.get_all_employees(),
        )

    # ---- applying for leave
    @app.route("/apply", methods=["GET", "POST"])
    @employee_required
    def apply_leave():
        form = {"from_date": "", "to_date": "", "reason": ""}
        if request.method == "POST":
            form = {key: request.form.get(key, "") for key in form}
            errors, from_date, to_date, days = validate_leave_request(
                form["from_date"], form["to_date"], form["reason"],
                db.get_active_ranges(g.user["id"]),
            )
            if errors:
                for message in errors:
                    flash(message, "error")
            else:
                db.create_leave_request(g.user["id"], from_date, to_date, days,
                                        form["reason"].strip())
                flash(f"Leave request for {days} day(s) sent to the manager.", "success")
                if days > g.user["balance"]:
                    flash(f"Note: you have only {g.user['balance']} day(s) left, so the "
                          f"manager will not be able to approve this request.", "warning")
                return redirect(url_for("employee_dashboard"))
        return render_template("apply.html", form=form, today=date.today().isoformat())

    # ---- manager decisions
    @app.route("/manager/request/<int:request_id>/<action>", methods=["POST"])
    @manager_required
    def decide_request(request_id, action):
        if action == "approve":
            ok, message = db.approve_request(request_id)
        elif action == "reject":
            ok, message = db.reject_request(request_id)
        else:
            abort(404)
        flash(message, "success" if ok else "error")
        return redirect(url_for("manager_dashboard"))

    @app.route("/manager/unlock/<int:user_id>", methods=["POST"])
    @manager_required
    def unlock_account(user_id):
        db.unlock_user(user_id)
        flash("Account unlocked.", "success")
        return redirect(url_for("manager_dashboard"))


app = create_app()

if __name__ == "__main__":
    app.run(debug=True)
