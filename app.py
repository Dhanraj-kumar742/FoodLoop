import logging
import os
import secrets
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import Flask, jsonify, render_template, request
from werkzeug.middleware.proxy_fix import ProxyFix

import captcha
import timeutil
from api import api
from auth import auth, create_user
from config import BASE_DIR, load_env_file, read_settings
from database import close_connection, connection, init_db, number, one
from pages import pages
from security import check_csrf, csrf_token, current_user
from services import CATEGORIES, FOOD_TYPES, STATUS_NAMES

logging.basicConfig(format="%(asctime)s %(levelname)s %(message)s", level=logging.INFO)


def ensure_admin(app):
    email, password = app.config["ADMIN_EMAIL"], app.config["ADMIN_PASSWORD"]
    if not email or not password:
        return
    if len(password) < 8:
        app.logger.warning("Admin not created: FOODLOOP_ADMIN_PASSWORD needs 8 or more characters.")
        return
    with app.app_context():
        connection().execute("BEGIN IMMEDIATE")
        if not one("SELECT 1 FROM users WHERE email = ?", (email,)):
            create_user("Administrator", email, password, "admin")
        connection().commit()


def create_app(overrides=None):
    load_env_file()
    app = Flask(__name__)
    app.config.update(read_settings())
    app.config.update(overrides or {})
    if app.config["ON_RENDER"]:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1)

    init_db(app.config["DB"], app.config["APP_TZ"])
    ensure_admin(app)

    app.register_blueprint(pages)
    app.register_blueprint(auth)
    app.register_blueprint(api)
    app.teardown_appcontext(close_connection)
    app.before_request(check_csrf)

    tz = app.config["APP_TZ"]
    app.jinja_env.filters["pretty"] = lambda value: timeutil.pretty(value, tz)
    app.jinja_env.filters["for_input"] = lambda value: timeutil.for_input(value, tz)

    @app.context_processor
    def shared_values():
        user = current_user()
        unread = 0
        if user:
            unread = number("SELECT COUNT(*) FROM notifications WHERE user_id = ? AND is_read = 0",
                            (user["id"],))
        return {
            "user": user, "unread": unread, "csrf_token": csrf_token, "now": timeutil.now,
            "tz_label": datetime.now(ZoneInfo(tz)).tzname(), "CATEGORIES": CATEGORIES,
            "FOOD_TYPES": FOOD_TYPES, "STATUS_NAMES": STATUS_NAMES,
            "turnstile_key": app.config["TURNSTILE_SITE_KEY"] if captcha.use_turnstile() else "",
        }

    @app.after_request
    def security_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        if current_user() and not request.path.startswith("/static/"):
            response.headers["Cache-Control"] = "no-store"
        if app.config["SESSION_COOKIE_SECURE"]:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    def show_error(problem):
        messages = {403: "You do not have permission to open this page.",
                    404: "We could not find that page.",
                    413: "That file is too large. The limit is 5 MB.",
                    500: "Something went wrong on our side. Please try again."}
        code = getattr(problem, "code", 500) or 500
        if request.path.startswith("/api/"):
            return jsonify(error=messages.get(code, "Request failed.")), code
        return render_template("error.html", code=code, message=messages.get(code, "Request failed.")), code

    for code in (403, 404, 413, 500):
        app.register_error_handler(code, show_error)
    return app


def ensure_local_admin():
    """For `python app.py` only: make an admin login on the first run and save it in .env."""
    if not os.environ.get("FOODLOOP_ADMIN_PASSWORD"):
        os.environ.setdefault("FOODLOOP_ADMIN_EMAIL", "admin@foodloop.local")
        os.environ["FOODLOOP_ADMIN_PASSWORD"] = secrets.token_urlsafe(9)
        with open(os.path.join(BASE_DIR, ".env"), "a", encoding="utf-8") as file:
            file.write(f"\nFOODLOOP_ADMIN_EMAIL={os.environ['FOODLOOP_ADMIN_EMAIL']}\n"
                       f"FOODLOOP_ADMIN_PASSWORD={os.environ['FOODLOOP_ADMIN_PASSWORD']}\n")
    print(f"\n  Admin login: {os.environ.get('FOODLOOP_ADMIN_EMAIL')} "
          f"(password is in .env)\n")


if __name__ == "__main__":
    load_env_file()
    ensure_local_admin()
    create_app().run(host="0.0.0.0", port=5000)
else:
    app = create_app()
