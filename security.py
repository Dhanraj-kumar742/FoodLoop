import secrets
import time
from functools import wraps

from flask import abort, current_app, g, jsonify, redirect, request, session, url_for

from database import one


def error(message, code=400):
    return jsonify(error=message), code


def current_user():
    if "user" not in g:
        g.user = None
        if session.get("user_id"):
            user = one("""SELECT users.*, agencies.verified AS verified, agencies.ref_id AS agency_ref
                FROM users LEFT JOIN agencies ON agencies.id = users.agency_id
                WHERE users.id = ?""", (session["user_id"],))
            if user and not user["blocked"]:
                g.user = user
            else:
                session.clear()
    return g.user


def role_required(*roles):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            user = current_user()
            is_api = request.path.startswith("/api/")
            if not user:
                if is_api:
                    return error("Please sign in first.", 401)
                return redirect(url_for("auth.login", next=request.path))
            if user["role"] not in roles:
                if is_api:
                    return error("You do not have permission to do this.", 403)
                abort(403)
            return view(*args, **kwargs)
        return wrapper
    return decorator


def csrf_token():
    if "csrf" not in session:
        session["csrf"] = secrets.token_urlsafe(24)
    return session["csrf"]


def check_csrf():
    if request.method != "POST":
        return None
    sent = request.headers.get("X-CSRF-Token") or request.form.get("csrf", "")
    if not sent or not secrets.compare_digest(sent.encode(), session.get("csrf", "").encode()):
        return error("Your session expired. Reload the page and try again.", 400)
    return None


def too_many(action):
    hits = current_app.extensions.setdefault("hits", {})
    key = (action, request.remote_addr)
    current = time.time()
    recent = [t for t in hits.get(key, []) if current - t < 60]
    hits[key] = recent
    if len(recent) >= current_app.config["RATE"]:
        return True
    recent.append(current)
    return False


def rate_limit(action):
    def decorator(view):
        @wraps(view)
        def wrapper(*args, **kwargs):
            if request.method == "POST" or action == "captcha":
                if too_many(action):
                    return error("Too many requests. Please wait a minute.", 429)
            return view(*args, **kwargs)
        return wrapper
    return decorator
