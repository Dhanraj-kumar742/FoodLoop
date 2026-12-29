import re

from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from database import connection, one, set_ref
from security import current_user, rate_limit
from services import notify
from timeutil import now

auth = Blueprint("auth", __name__)
HOMES = {"donor": "pages.donor", "ngo": "pages.ngo", "admin": "pages.admin_overview"}
DUMMY_HASH = generate_password_hash("not-a-real-password")


def read_point(data):
    try:
        lat, lng = float(data.get("lat") or ""), float(data.get("lng") or "")
    except ValueError:
        return None, None
    if -90 <= lat <= 90 and -180 <= lng <= 180:
        return lat, lng
    return None, None


def check_registration(data):
    if data.get("role") not in ("donor", "ngo"):
        return "Choose whether you are a donor or an NGO."
    if not data.get("name", "").strip():
        return "Enter your name or organisation name."
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", data.get("email", "").strip()):
        return "Enter a valid email address."
    if len(data.get("password", "")) < 8:
        return "Password must have at least 8 characters."
    if data.get("password") != data.get("confirm"):
        return "The two passwords do not match."
    if not 7 <= len(re.sub(r"\D", "", data.get("phone", ""))) <= 15:
        return "Enter a valid phone number."
    return None


def create_user(name, email, password, role, phone="", address="", lat=None, lng=None, food_pref="any"):
    db = connection()
    agency_id = None
    if role == "ngo":
        agency_id = db.execute("INSERT INTO agencies (name, verified) VALUES (?, 0)", (name,)).lastrowid
        set_ref(db, "agencies", "ref_id", "AGY", agency_id)
    user_id = db.execute("""INSERT INTO users (name, email, password_hash, role, phone, address,
        lat, lng, food_pref, agency_id, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
        (name, email, generate_password_hash(password), role, phone, address, lat, lng,
         food_pref, agency_id, now())).lastrowid
    set_ref(db, "users", "ref_id", "USR", user_id)
    return user_id


def sign_in(user_id):
    session.clear()
    session.permanent = True
    session["user_id"] = user_id


@auth.route("/register", methods=["GET", "POST"])
@rate_limit("register")
def register():
    if current_user():
        return redirect(url_for(HOMES[current_user()["role"]]))
    if request.method == "POST":
        data = request.form
        message = check_registration(data)
        email = data.get("email", "").strip().lower()
        if not message and one("SELECT 1 FROM users WHERE email = ?", (email,)):
            message = "An account with this email already exists."
        if message:
            flash(message, "error")
            return render_template("register.html", form=data), 400
        lat, lng = read_point(data)
        preference = data.get("food_pref") if data.get("food_pref") in ("vegetarian", "vegan") else "any"
        name = data["name"].strip()[:100]
        user_id = create_user(name, email, data["password"], data["role"], data["phone"].strip()[:20],
                              data.get("address", "").strip()[:200], lat, lng, preference)
        if data["role"] == "ngo":
            admin = one("SELECT id FROM users WHERE role = 'admin'")
            notify(admin and admin["id"], f"{name} is waiting for NGO verification.", "/admin/users")
        connection().commit()
        sign_in(user_id)
        flash("Account created. Welcome to FoodLoop!", "success")
        return redirect(url_for(HOMES[data["role"]]))
    return render_template("register.html", form={"role": request.args.get("role", "donor")})


@auth.route("/login", methods=["GET", "POST"])
@rate_limit("login")
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        user = one("SELECT * FROM users WHERE email = ?", (email,))
        valid = check_password_hash(user["password_hash"] if user else DUMMY_HASH,
                                    request.form.get("password", ""))
        if not user or not valid:
            flash("Wrong email or password.", "error")
            return render_template("login.html", email=email), 401
        if user["blocked"]:
            flash("This account is blocked. Contact the administrator.", "error")
            return render_template("login.html", email=email), 403
        sign_in(user["id"])
        target = request.args.get("next", "")
        if not target.startswith("/") or target.startswith("//") or "\\" in target:
            target = url_for(HOMES[user["role"]])
        return redirect(target)
    return render_template("login.html", email="")


@auth.route("/logout", methods=["POST"])
def logout():
    session.clear()
    return redirect(url_for("pages.home"))
