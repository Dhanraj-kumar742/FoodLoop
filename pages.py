import csv
import io
import os
import uuid

from flask import Blueprint, Response, abort, current_app, render_template, request

from database import connection, execute, number, one, select
from security import current_user, role_required
from services import (can_see_private, donations_per_day, find_listings, history, impact,
                      map_points, recommendations, refresh_expiry)

pages = Blueprint("pages", __name__)

ORDER_SQL = """SELECT orders.*, agencies.name AS agency, listings.food, listings.location,
    listings.provider, listings.deadline, listings.donor_id
    FROM orders JOIN listings ON listings.id = orders.listing_id
    LEFT JOIN agencies ON agencies.id = orders.agency_id"""


@pages.route("/")
def home():
    featured = find_listings({})[:3]
    if not featured:
        featured = find_listings({"availability": "all"})[::-1][:3]
    photo = os.path.join(current_app.static_folder, "images", "hero.jpg")
    hero = "images/hero.jpg" if os.path.exists(photo) else "images/hero.svg"
    return render_template("home.html", stats=impact(), featured=featured, hero=hero)


@pages.route("/find")
def find():
    user = current_user()
    viewer = user if user and user["role"] == "ngo" else None
    listings = find_listings(request.args, viewer)
    return render_template("find.html", listings=listings, filters=request.args,
                           points=map_points(listings, user))


@pages.route("/donation/<int:listing_id>")
def donation(listing_id):
    refresh_expiry()
    listing = one("SELECT * FROM listings WHERE id = ?", (listing_id,))
    if not listing:
        abort(404)
    user = current_user()
    private = can_see_private(listing, user)
    orders = []
    if private:
        orders = select(ORDER_SQL + " WHERE orders.listing_id = ? ORDER BY orders.id DESC", (listing_id,))
        if user["role"] == "ngo":
            orders = [o for o in orders if o["agency_id"] == user["agency_id"]]
    donor = None
    if private and listing["donor_id"]:
        donor = one("SELECT name, phone FROM users WHERE id = ?", (listing["donor_id"],))
    editable = bool(user and listing["donor_id"] == user["id"] and listing["status"] == "available"
                    and not number("SELECT COUNT(*) FROM orders WHERE listing_id = ? "
                                   "AND status != 'cancelled'", (listing_id,)))
    return render_template("donation.html", item=listing, private=private, orders=orders, donor=donor,
                           editable=editable, points=map_points([listing], user))


@pages.route("/provide")
@role_required("donor")
def donor():
    refresh_expiry()
    user = current_user()
    listings = select("SELECT * FROM listings WHERE donor_id = ? ORDER BY id DESC", (user["id"],))
    pending = select(ORDER_SQL + " WHERE listings.donor_id = ? AND orders.status = 'placed' "
                     "ORDER BY listings.deadline", (user["id"],))
    totals = {
        "total": len(listings),
        "active": sum(x["status"] in ("available", "accepted") for x in listings),
        "completed": sum(x["status"] == "picked_up" for x in listings),
        "portions": number("""SELECT SUM(orders.portions) FROM orders JOIN listings
            ON listings.id = orders.listing_id
            WHERE listings.donor_id = ? AND orders.status = 'collected'""", (user["id"],)),
    }
    return render_template("donor.html", listings=listings, pending=pending, totals=totals)


@pages.route("/provide/new")
@role_required("donor")
def new_donation():
    return render_template("donation_form.html", item=None, submit_key=uuid.uuid4().hex)


@pages.route("/provide/<int:listing_id>/edit")
@role_required("donor")
def edit_donation(listing_id):
    item = one("SELECT * FROM listings WHERE id = ? AND donor_id = ?", (listing_id, current_user()["id"]))
    if not item:
        abort(404)
    return render_template("donation_form.html", item=item, submit_key="")


@pages.route("/agency")
@role_required("ngo")
def ngo():
    refresh_expiry()
    user = current_user()
    orders = select(ORDER_SQL + " WHERE orders.agency_id = ? ORDER BY orders.id DESC",
                    (user["agency_id"],))
    recommended = recommendations(user) if user["verified"] else []
    return render_template("ngo.html", orders=orders, recommended=recommended)


@pages.route("/admin")
@role_required("admin")
def admin_overview():
    refresh_expiry()
    totals = {
        "Registered users": number("SELECT COUNT(*) FROM users"),
        "Donors": number("SELECT COUNT(*) FROM users WHERE role = 'donor'"),
        "NGOs": number("SELECT COUNT(*) FROM users WHERE role = 'ngo'"),
        "Total donations": number("SELECT COUNT(*) FROM listings"),
        "Completed": number("SELECT COUNT(*) FROM listings WHERE status = 'picked_up'"),
        "Pending": number("SELECT COUNT(*) FROM listings WHERE status IN ('available', 'accepted')"),
        "Portions rescued": impact()["rescued"],
    }
    statuses = {row["status"]: row["total"] for row in
                select("SELECT status, COUNT(*) AS total FROM listings GROUP BY status")}
    ngo_activity = select("""SELECT agencies.name, COUNT(orders.id) AS orders,
        COALESCE(SUM(CASE WHEN orders.status = 'collected' THEN orders.portions END), 0) AS collected
        FROM agencies JOIN orders ON orders.agency_id = agencies.id
        GROUP BY agencies.id ORDER BY collected DESC, orders DESC LIMIT 10""")
    recent = select("SELECT * FROM listings ORDER BY id DESC LIMIT 6")
    return render_template("admin_overview.html", totals=totals, daily=donations_per_day(),
                           statuses=statuses, ngo_activity=ngo_activity, recent=recent, stats=impact())


@pages.route("/admin/users")
@role_required("admin")
def admin_users():
    users = select("""SELECT users.*, agencies.verified FROM users
        LEFT JOIN agencies ON agencies.id = users.agency_id ORDER BY users.id DESC""")
    return render_template("admin_users.html", users=users)


@pages.route("/admin/donations")
@role_required("admin")
def admin_donations():
    refresh_expiry()
    return render_template("admin_donations.html",
                           listings=select("SELECT * FROM listings ORDER BY id DESC"),
                           pending=select(ORDER_SQL + " WHERE orders.status = 'placed' ORDER BY orders.id"))


def report_rows():
    return history(current_user(), request.args.get("status", ""), request.args.get("start", ""),
                   request.args.get("end", ""))


@pages.route("/history")
@role_required("donor", "ngo", "admin")
def reports():
    return render_template("history.html", rows=report_rows(), filters=request.args)


def safe_cell(value):
    text = str(value if value is not None else "")
    return "'" + text if text.startswith(("=", "+", "-", "@", "\t", "\r")) else text


@pages.route("/history.csv")
@role_required("donor", "ngo", "admin")
def export():
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Reference", "Food", "Donor", "Portions", "Status", "Created (UTC)", "Pickup ID"])
    for row in report_rows():
        writer.writerow([safe_cell(row[key]) for key in
                         ("ref_id", "food", "party", "portions", "status", "created_at", "pickup_ref")])
    return Response(output.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": "attachment; filename=foodloop-report.csv"})


@pages.route("/notifications")
@role_required("donor", "ngo", "admin")
def notifications():
    refresh_expiry()
    user_id = current_user()["id"]
    rows = select("SELECT * FROM notifications WHERE user_id = ? ORDER BY id DESC LIMIT 50", (user_id,))
    execute("UPDATE notifications SET is_read = 1 WHERE user_id = ?", (user_id,))
    return render_template("notifications.html", rows=rows)


@pages.route("/healthz")
def health():
    connection().execute("SELECT 1")
    return {"ok": True}
