"""Business rules shared by pages and API."""
import math

from flask import current_app

from database import connection, number, one, select
from timeutil import local, now

CATEGORIES = {"cooked": "Cooked meal", "bakery": "Bakery", "produce": "Fruits and vegetables",
              "packaged": "Packaged food", "dairy": "Dairy", "beverages": "Beverages", "other": "Other"}
FOOD_TYPES = {"vegetarian": "Vegetarian", "vegan": "Vegan", "non_vegetarian": "Non-vegetarian",
              "other": "Other"}
STATUS_NAMES = {"available": "Available", "accepted": "Accepted", "picked_up": "Completed",
                "expired": "Expired", "cancelled": "Cancelled", "placed": "Awaiting pickup",
                "collected": "Collected"}
URGENT_HOURS = 2


def notify(user_id, message, link):
    if user_id:
        connection().execute(
            "INSERT INTO notifications (user_id, message, link, created_at) VALUES (?, ?, ?, ?)",
            (user_id, message, link, now()))


def refresh_expiry():
    db = connection()
    soon = select("""SELECT id, food, donor_id FROM listings WHERE status = 'available'
        AND reminded = 0 AND deadline > ? AND deadline <= ?""", (now(), now(URGENT_HOURS)))
    for listing in soon:
        claimed = db.execute("UPDATE listings SET reminded = 1 WHERE id = ? AND reminded = 0",
                             (listing["id"],)).rowcount
        if claimed:
            notify(listing["donor_id"], f"{listing['food']} expires within {URGENT_HOURS} hours.",
                   f"/donation/{listing['id']}")
    db.execute("UPDATE listings SET status = 'expired' WHERE status = 'available' AND deadline <= ?",
               (now(),))
    db.commit()


def update_status(listing_id):
    listing = one("SELECT * FROM listings WHERE id = ?", (listing_id,))
    if listing["status"] == "cancelled":
        return
    waiting = number("SELECT COUNT(*) FROM orders WHERE listing_id = ? AND status = 'placed'",
                     (listing_id,))
    if listing["remaining"] > 0:
        status = "available" if listing["deadline"] > now() else "expired"
    else:
        status = "accepted" if waiting else "picked_up"
    connection().execute("UPDATE listings SET status = ? WHERE id = ?", (status, listing_id))


def distance_km(a, b):
    if None in (a.get("lat"), a.get("lng"), b.get("lat"), b.get("lng")):
        return None
    lat1, lat2 = math.radians(a["lat"]), math.radians(b["lat"])
    d_lat = lat2 - lat1
    d_lng = math.radians(b["lng"] - a["lng"])
    h = math.sin(d_lat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(d_lng / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


def suits(food_type, preference):
    if preference == "vegan":
        return food_type == "vegan"
    if preference == "vegetarian":
        return food_type in ("vegetarian", "vegan")
    return True


def find_listings(filters, viewer=None):
    """Search donations. Filters: q, food_type, category, distance, urgency, availability."""
    refresh_expiry()
    rows = select("SELECT * FROM listings ORDER BY deadline")
    search = filters.get("q", "").strip().lower()
    urgency = filters.get("urgency", "")
    try:
        max_km = float(filters.get("distance") or 0)
    except ValueError:
        max_km = 0

    result = []
    for row in rows:
        row["distance"] = distance_km(viewer, row) if viewer else None
        row["urgent"] = row["status"] == "available" and row["deadline"] <= now(URGENT_HOURS)
        if filters.get("availability", "available") == "available" and row["status"] != "available":
            continue
        if search and search not in f"{row['food']} {row['provider']} {row['area']}".lower():
            continue
        if filters.get("food_type") and row["food_type"] != filters["food_type"]:
            continue
        if filters.get("category") and row["category"] != filters["category"]:
            continue
        if urgency in ("2", "6", "24") and not (row["status"] == "available"
                                                and row["deadline"] <= now(int(urgency))):
            continue
        if max_km and (row["distance"] is None or row["distance"] > max_km):
            continue
        result.append(row)
    return result


def recommendations(user):
    matches = [row for row in find_listings({}, user) if suits(row["food_type"], user["food_pref"])]
    matches.sort(key=lambda r: (r["distance"] if r["distance"] is not None else 99999, r["deadline"]))
    return matches[:3]


def notify_new_donation(listing):
    ngos = select("""SELECT users.* FROM users JOIN agencies ON agencies.id = users.agency_id
        WHERE users.role = 'ngo' AND users.blocked = 0 AND agencies.verified = 1""")
    for ngo in ngos:
        km = distance_km(ngo, listing)
        if suits(listing["food_type"], ngo["food_pref"]) and (km is None or km <= 25):
            away = f" about {km:.1f} km away" if km is not None else ""
            notify(ngo["id"], f"New donation: {listing['food']}{away}.", f"/donation/{listing['id']}")


def can_see_private(listing, user):
    if not user:
        return False
    if user["role"] == "admin" or listing["donor_id"] == user["id"]:
        return True
    return bool(user["role"] == "ngo" and number(
        "SELECT COUNT(*) FROM orders WHERE listing_id = ? AND agency_id = ? AND status != 'cancelled'",
        (listing["id"], user["agency_id"])))


def public_point(listing):
    """About 1 km accuracy, so an exact address is never shown publicly."""
    if listing["lat"] is None or listing["lng"] is None or (not listing["lat"] and not listing["lng"]):
        return None
    return {"lat": round(listing["lat"], 2), "lng": round(listing["lng"], 2)}


def map_points(listings, user=None):
    points = []
    for row in listings:
        point = public_point(row)
        if not point:
            continue
        if user and can_see_private(row, user):
            point = {"lat": row["lat"], "lng": row["lng"]}
        point.update(title=row["food"], text=row["area"] or "", link=f"/donation/{row['id']}")
        points.append(point)
    return points


def impact():
    rescued = number("SELECT SUM(portions) FROM orders WHERE status = 'collected'")
    wasted = number("SELECT SUM(remaining) FROM listings WHERE status = 'expired'")
    return {
        "rescued": rescued,
        "completed": number("SELECT COUNT(*) FROM listings WHERE status = 'picked_up'"),
        "open": number("SELECT COUNT(*) FROM listings WHERE status = 'available'"),
        "donors": number("SELECT COUNT(DISTINCT donor_id) FROM listings WHERE created_at >= ?",
                         (now(-24 * 30),)),
        "ngos": number("""SELECT COUNT(*) FROM users JOIN agencies ON agencies.id = users.agency_id
            WHERE users.role = 'ngo' AND users.blocked = 0 AND agencies.verified = 1"""),
        "expired_portions": wasted,
        "rescue_rate": round(100 * rescued / (rescued + wasted)) if rescued + wasted else None,
    }


def donations_per_day(days=14):
    tz = current_app.config["APP_TZ"]
    counts = {}
    for back in range(days - 1, -1, -1):
        counts[local(now(-24 * back), tz).strftime("%d %b")] = 0
    for row in select("SELECT created_at FROM listings WHERE created_at IS NOT NULL"):
        day = local(row["created_at"], tz).strftime("%d %b")
        if day in counts:
            counts[day] += 1
    return counts


def history(user, status="", start="", end=""):
    """Donation rows for reports, limited to what this user is allowed to see."""
    refresh_expiry()
    tz = current_app.config["APP_TZ"]
    if user["role"] == "ngo":
        rows = select("""SELECT orders.ref_id, listings.id AS listing_id, listings.food,
            listings.provider AS party, orders.portions, orders.status, orders.created_at,
            orders.pickup_ref FROM orders JOIN listings ON listings.id = orders.listing_id
            WHERE orders.agency_id = ? ORDER BY orders.id DESC""", (user["agency_id"],))
    else:
        where = "" if user["role"] == "admin" else "WHERE donor_id = ?"
        values = () if user["role"] == "admin" else (user["id"],)
        rows = select(f"""SELECT ref_id, id AS listing_id, food, provider AS party,
            quantity AS portions, status, created_at, '' AS pickup_ref
            FROM listings {where} ORDER BY id DESC""", values)

    result = []
    for row in rows:
        day = local(row["created_at"], tz).strftime("%Y-%m-%d") if row["created_at"] else ""
        if status and row["status"] != status:
            continue
        if (start and day < start) or (end and (not day or day > end)):
            continue
        result.append(row)
    return result
