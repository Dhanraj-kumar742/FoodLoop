import json
import os
import urllib.request
import uuid

from flask import Blueprint, current_app, flash, jsonify, request
from PIL import Image

import captcha
from database import connection, execute, new_pickup_code, number, one, select, set_ref
from security import current_user, error, rate_limit, role_required
from services import (CATEGORIES, FOOD_TYPES, find_listings, impact, notify,
                      notify_new_donation, public_point, refresh_expiry, update_status)
from timeutil import now, to_utc

api = Blueprint("api", __name__)
MAX_PORTIONS = 100000


def form_data():
    if request.is_json:
        data = request.get_json(silent=True)
        return data if isinstance(data, dict) else {}
    return request.form


def done(message, redirect_to=None, code=200, **extra):
    """Success reply. The message is also shown on the next page."""
    flash(message, "success")
    return jsonify(ok=True, message=message, redirect=redirect_to, **extra), code


def check_listing(data):
    try:
        quantity = int(data.get("quantity", 0))
        deadline = to_utc(data["deadline"], current_app.config["APP_TZ"])
        prepared = data.get("prepared_at")
        prepared = to_utc(prepared, current_app.config["APP_TZ"]) if prepared else None
        lat = float(data["lat"]) if data.get("lat") not in (None, "") else None
        lng = float(data["lng"]) if data.get("lng") not in (None, "") else None
    except (KeyError, TypeError, ValueError):
        return None, "Enter a valid portion count, date and location."

    text = {name: str(data.get(name, "")).strip()[:limit] for name, limit in [
        ("food", 100), ("location", 200), ("area", 80), ("description", 500), ("allergens", 300),
        ("storage", 300), ("instructions", 300), ("quantity_note", 60)]}
    if not text["food"]:
        return None, "Enter the food name."
    if not text["location"] or not text["area"]:
        return None, "Enter both the area and the full pickup address."
    if not 1 <= quantity <= MAX_PORTIONS:
        return None, f"Portions must be between 1 and {MAX_PORTIONS}."
    if deadline <= now():
        return None, "The pickup deadline is already past."
    if prepared and (prepared > now() or prepared >= deadline):
        return None, "Preparation time must be in the past and before the deadline."
    if data.get("category") not in CATEGORIES:
        return None, "Choose a food category."
    if data.get("food_type") not in FOOD_TYPES:
        return None, "Choose a valid food type."
    if data["category"] == "cooked" and not prepared:
        return None, "Cooked food needs a preparation time."
    if str(data.get("condition_confirmed", "")).lower() not in ("1", "true", "yes", "on"):
        return None, "Confirm that the food is safe, fresh and handled hygienically."
    if lat is not None and lng is not None and not (-90 <= lat <= 90 and -180 <= lng <= 180):
        return None, "The map location is not valid."

    text.update(quantity=quantity, deadline=deadline, prepared_at=prepared, lat=lat, lng=lng,
                category=data["category"], food_type=data["food_type"])
    return text, None


def save_photo(photo):
    if not photo or not photo.filename:
        return None, None
    photo.stream.seek(0, os.SEEK_END)
    if photo.stream.tell() > 5 * 1024 * 1024:
        return None, "Photo must be 5 MB or smaller."
    photo.stream.seek(0)
    try:
        image = Image.open(photo.stream)
        if image.format not in ("JPEG", "PNG", "WEBP"):
            raise ValueError("wrong type")
        image = image.convert("RGB")
        image.thumbnail((1400, 1400))
    except Exception:
        return None, "Upload a valid JPG, PNG or WebP image."
    os.makedirs(current_app.config["UPLOAD_DIR"], exist_ok=True)
    name = uuid.uuid4().hex + ".jpg"
    image.save(os.path.join(current_app.config["UPLOAD_DIR"], name), "JPEG", quality=85)
    return "uploads/" + name, None  # saving again also removes photo location data


@api.get("/api/listings")
def list_listings():
    items = []
    for row in find_listings(request.args):
        point = public_point(row) or {"lat": None, "lng": None}
        item = {key: row[key] for key in ("id", "ref_id", "food", "quantity", "remaining", "deadline",
                                          "status", "area", "category", "food_type", "image")}
        item.update(point)
        items.append(item)
    return jsonify(items=items[:100], server_now=now())


@api.post("/api/listings")
@role_required("donor")
@rate_limit("post")
def create_listing():
    user = current_user()
    key = request.headers.get("Idempotency-Key") or form_data().get("submit_key")
    key = f"{user['id']}:{key}" if key else None
    if key:
        old = one("""SELECT listings.id, listings.ref_id FROM idempotency
            JOIN listings ON listings.id = idempotency.listing_id WHERE idempotency.key = ?""", (key,))
        if old:
            return jsonify(id=old["id"], ref_id=old["ref_id"], redirect=f"/donation/{old['id']}")
    values, message = check_listing(form_data())
    if message:
        return error(message)
    values["image"], message = save_photo(request.files.get("photo"))
    if message:
        return error(message)
    values.update(provider=user["name"], donor_id=user["id"], remaining=values["quantity"],
                  created_at=now(), condition_confirmed=1)

    db = connection()
    columns = ", ".join(values)
    marks = ", ".join(":" + name for name in values)
    listing_id = db.execute(f"INSERT INTO listings ({columns}) VALUES ({marks})", values).lastrowid
    ref = set_ref(db, "listings", "ref_id", "FOOD", listing_id)
    if key:
        db.execute("INSERT INTO idempotency (key, listing_id) VALUES (?, ?)", (key, listing_id))
    notify_new_donation({**values, "id": listing_id})
    db.commit()
    return done(f"Donation {ref} posted. Verified NGOs can see it now.", f"/donation/{listing_id}",
                201, id=listing_id, ref_id=ref)


def owned_listing(listing_id):
    listing = one("SELECT * FROM listings WHERE id = ?", (listing_id,))
    user = current_user()
    if listing and (user["role"] == "admin" or listing["donor_id"] == user["id"]):
        return listing
    return None


@api.post("/api/listings/<int:listing_id>/edit")
@role_required("donor")
def edit_listing(listing_id):
    refresh_expiry()
    listing = owned_listing(listing_id)
    if not listing:
        return error("Donation not found.", 404)
    values, message = check_listing(form_data())
    if message:
        return error(message)
    image, message = save_photo(request.files.get("photo"))
    if message:
        return error(message)
    values["image"] = image or listing["image"]
    values.update(remaining=values["quantity"], reminded=0)
    changes = ", ".join(f"{name} = :{name}" for name in values)
    values["row_id"] = listing_id
    db = connection()
    cursor = db.execute(f"""UPDATE listings SET {changes} WHERE id = :row_id AND status = 'available'
        AND NOT EXISTS (SELECT 1 FROM orders WHERE listing_id = :row_id AND status != 'cancelled')""",
                        values)
    if not cursor.rowcount:
        db.rollback()
        return error("Only open donations that no NGO has accepted can be edited.", 409)
    db.commit()
    return done("Donation updated.", f"/donation/{listing_id}")


@api.post("/api/listings/<int:listing_id>/cancel")
@role_required("donor", "admin")
def cancel_listing(listing_id):
    refresh_expiry()
    listing = owned_listing(listing_id)
    if not listing:
        return error("Donation not found.", 404)
    db = connection()
    cursor = db.execute("""UPDATE listings SET status = 'cancelled'
        WHERE id = ? AND status IN ('available', 'accepted')""", (listing_id,))
    if not cursor.rowcount:
        db.rollback()
        return error("This donation can no longer be cancelled.", 409)
    for order in select("SELECT * FROM orders WHERE listing_id = ? AND status = 'placed'", (listing_id,)):
        notify(order["user_id"], f"{listing['food']} was cancelled. Please do not travel to collect it.",
               f"/donation/{listing_id}")
    db.execute("UPDATE orders SET status = 'cancelled' WHERE listing_id = ? AND status = 'placed'",
               (listing_id,))
    db.commit()
    return done("Donation cancelled.", f"/donation/{listing_id}")


@api.get("/api/captcha")
@role_required("ngo")
@rate_limit("captcha")
def get_captcha():
    if captcha.use_turnstile():
        return error("This server uses Cloudflare Turnstile.", 404)
    captcha_id, image = captcha.create()
    response = jsonify(id=captcha_id, image=image)
    response.headers["Cache-Control"] = "no-store"
    return response


@api.post("/api/listings/<int:listing_id>/orders")
@role_required("ngo")
@rate_limit("order")
def place_order(listing_id):
    refresh_expiry()
    user = current_user()
    data = form_data()
    if not user["verified"]:
        return error("Your NGO must be verified by an admin before accepting food.", 403)
    try:
        portions = int(str(data.get("portions", "")))
    except ValueError:
        return error("Enter a whole number of portions.")
    if not 1 <= portions <= MAX_PORTIONS:
        return error("Accept at least 1 portion.")
    name = str(data.get("contact_name", "")).strip()[:80]
    phone = str(data.get("contact_phone", "")).strip()[:20]
    if not name:
        return error("Enter the name of the person collecting.")
    if not 7 <= sum(c.isdigit() for c in phone) <= 15 or any(c not in "0123456789+-() " for c in phone):
        return error("Enter a valid contact phone number.")
    listing = one("SELECT * FROM listings WHERE id = ?", (listing_id,))
    if not listing:
        return error("Donation not found.", 404)
    if listing["deadline"] <= now():
        return error("EXPIRED - This food is no longer available.", 410)
    failed = captcha.check(data)
    if failed:
        return failed

    db = connection()
    # one guarded UPDATE, so two NGOs can never take the same portions
    cursor = db.execute("""UPDATE listings SET remaining = remaining - ?
        WHERE id = ? AND status = 'available' AND remaining >= ? AND deadline > ?""",
        (portions, listing_id, portions, now()))
    if not cursor.rowcount:
        db.rollback()
        latest = one("SELECT remaining, status FROM listings WHERE id = ?", (listing_id,))
        if latest["status"] == "available":
            return error(f"Only {latest['remaining']} portions are left.", 409)
        return error("This donation is no longer available.", 409)
    order_id = db.execute("""INSERT INTO orders (listing_id, agency_id, user_id, portions,
        contact_name, contact_phone, notes, created_at, pickup_code) VALUES (?,?,?,?,?,?,?,?,?)""",
        (listing_id, user["agency_id"], user["id"], portions, name, phone,
         str(data.get("notes", "")).strip()[:300], now(), new_pickup_code())).lastrowid
    ref = set_ref(db, "orders", "ref_id", "ORD", order_id)
    update_status(listing_id)
    notify(listing["donor_id"], f"{user['name']} accepted {portions} portions of {listing['food']}.",
           f"/donation/{listing_id}")
    db.commit()
    return done(f"Accepted. Your order ID is {ref}. Show the pickup code to the donor.",
                f"/donation/{listing_id}", 201, id=order_id, ref_id=ref)


@api.post("/api/orders/<int:order_id>/pickup")
@role_required("donor", "admin")
@rate_limit("pickup")
def confirm_pickup(order_id):
    user = current_user()
    order = one("""SELECT orders.*, listings.donor_id, listings.food FROM orders
        JOIN listings ON listings.id = orders.listing_id WHERE orders.id = ?""", (order_id,))
    if not order or (user["role"] == "donor" and order["donor_id"] != user["id"]):
        return error("Order not found.", 404)
    if user["role"] == "donor" and str(form_data().get("code", "")).strip() != order["pickup_code"]:
        return error("That pickup code is not correct. Ask the NGO to show it again.")
    db = connection()
    cursor = db.execute("""UPDATE orders SET status = 'collected', collected_at = ?
        WHERE id = ? AND status = 'placed'""", (now(), order_id))
    if not cursor.rowcount:
        db.rollback()
        return error("This order was already completed or cancelled.", 409)
    pickup_ref = set_ref(db, "orders", "pickup_ref", "PICK", order_id)
    update_status(order["listing_id"])
    link = f"/donation/{order['listing_id']}"
    notify(order["user_id"], f"Pickup of {order['food']} verified ({pickup_ref}).", link)
    notify(order["donor_id"], f"Handover of {order['food']} completed ({pickup_ref}).", link)
    db.commit()
    return done(f"Pickup verified. Pickup ID: {pickup_ref}", link, pickup_ref=pickup_ref)


@api.post("/api/orders/<int:order_id>/cancel")
@role_required("ngo", "admin")
def cancel_order(order_id):
    refresh_expiry()
    user = current_user()
    order = one("""SELECT orders.*, listings.donor_id, listings.food FROM orders
        JOIN listings ON listings.id = orders.listing_id WHERE orders.id = ?""", (order_id,))
    if not order or (user["role"] == "ngo" and order["agency_id"] != user["agency_id"]):
        return error("Order not found.", 404)
    db = connection()
    cursor = db.execute("UPDATE orders SET status = 'cancelled' WHERE id = ? AND status = 'placed'",
                        (order_id,))
    if not cursor.rowcount:
        db.rollback()
        return error("This order was already completed or cancelled.", 409)
    db.execute("UPDATE listings SET remaining = remaining + ? WHERE id = ?",
               (order["portions"], order["listing_id"]))
    update_status(order["listing_id"])
    link = f"/donation/{order['listing_id']}"
    notify(order["donor_id"], f"An order for {order['food']} was cancelled.", link)
    if user["role"] == "admin":
        notify(order["user_id"], f"An admin cancelled your order for {order['food']}.", link)
    db.commit()
    return done("Order cancelled. The portions are available again.", link)


@api.get("/api/agencies")
def list_agencies():
    return jsonify(select("SELECT id, name, verified FROM agencies"))


@api.post("/api/agencies/<int:agency_id>/verify")
@role_required("admin")
def verify_agency(agency_id):
    verified = 0 if str(form_data().get("verified", "1")) == "0" else 1
    if not execute("UPDATE agencies SET verified = ? WHERE id = ?", (verified, agency_id)).rowcount:
        return error("NGO not found.", 404)
    user = one("SELECT id FROM users WHERE agency_id = ?", (agency_id,))
    notify(user and user["id"], "Your NGO is now verified. You can accept donations." if verified
           else "Your NGO verification was removed.", "/agency")
    connection().commit()
    return done("NGO verified." if verified else "Verification removed.")


@api.post("/api/users/<int:user_id>/block")
@role_required("admin")
def block_user(user_id):
    blocked = 0 if str(form_data().get("blocked", "1")) == "0" else 1
    cursor = execute("UPDATE users SET blocked = ? WHERE id = ? AND role != 'admin'", (blocked, user_id))
    if not cursor.rowcount:
        return error("This account cannot be changed.", 409)
    return done("Account blocked." if blocked else "Account unblocked.")


@api.get("/api/stats")
def stats():
    refresh_expiry()
    totals = impact()
    return jsonify(rescued=totals["rescued"], open=totals["open"], completed=totals["completed"])


@api.get("/api/admin/report")
@role_required("admin")
def admin_report():
    refresh_expiry()
    totals = impact()
    totals["total"] = number("SELECT COUNT(*) FROM listings")
    totals["users"] = number("SELECT COUNT(*) FROM users")
    return jsonify(totals=totals)


@api.get("/api/notifications/unread")
@role_required("donor", "ngo", "admin")
def unread():
    refresh_expiry()
    rows = select("""SELECT message FROM notifications WHERE user_id = ? AND is_read = 0
        ORDER BY id DESC""", (current_user()["id"],))
    return jsonify(count=len(rows), latest=rows[0]["message"] if rows else "")


def ask_ai(question):
    key, model = os.environ.get("GEMINI_API_KEY"), os.environ.get("GEMINI_MODEL")
    if not key or not model:
        return None
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    prompt = ("You are FoodLoop's help bot. Answer in two short sentences about donating food, "
              "accepting donations and pickup codes.")
    body = {"system_instruction": {"parts": [{"text": prompt}]},
            "contents": [{"parts": [{"text": question}]}]}
    ai_request = urllib.request.Request(url, json.dumps(body).encode(),
                                        {"Content-Type": "application/json", "x-goog-api-key": key})
    try:
        with urllib.request.urlopen(ai_request, timeout=5) as response:
            return json.load(response)["candidates"][0]["content"]["parts"][0]["text"]
    except Exception:
        return None


@api.post("/api/chat")
@rate_limit("chat")
def chat():
    answer = ask_ai(str(form_data().get("q", ""))[:300])
    return jsonify(a=answer, fallback=answer is None)
