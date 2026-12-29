import io
import json
import re
import sqlite3

import pytest
from PIL import Image

import captcha
from database import init_db

FUTURE = "2999-01-01T20:30"
PASSWORD = "good-password"


class User:
    """A signed-in browser: keeps cookies and sends the CSRF token."""

    def __init__(self, app):
        self.client = app.test_client()
        self.app = app

    def token(self):
        with self.client.session_transaction() as session:
            session.setdefault("csrf", "test-token")
            return session["csrf"]

    def post(self, url, data=None, **options):
        headers = {"X-CSRF-Token": self.token(), **options.pop("headers", {})}
        return self.client.post(url, data=data or {}, headers=headers, **options)

    def get(self, url):
        return self.client.get(url)

    def login(self, email, password=PASSWORD):
        return self.post("/login", {"email": email, "password": password})


def sql(app, query, values=()):
    db = sqlite3.connect(app.config["DB"])
    with db:
        rows = db.execute(query, values).fetchall()
    db.close()
    return rows


def register(app, role, email, **extra):
    user = User(app)
    data = {"role": role, "name": email.split("@")[0], "email": email, "password": PASSWORD,
            "confirm": PASSWORD, "phone": "9876543210", **extra}
    assert user.post("/register", data).status_code == 302
    user.id, user.agency = sql(app, "SELECT id, agency_id FROM users WHERE email = ?", (email,))[0]
    return user


@pytest.fixture()
def admin(app):
    user = User(app)
    assert user.login("admin@example.com", "admin-password").status_code == 302
    return user


@pytest.fixture()
def donor(app):
    return register(app, "donor", "donor@example.com")


def make_ngo(app, admin, email="ngo@example.com", **extra):
    ngo = register(app, "ngo", email, **extra)
    assert admin.post(f"/api/agencies/{ngo.agency}/verify").status_code == 200
    return ngo


@pytest.fixture()
def ngo(app, admin):
    return make_ngo(app, admin)


def donation(**changes):
    return {"food": "Veg biryani", "quantity": "10", "category": "cooked", "food_type": "vegetarian",
            "prepared_at": "2026-01-01T10:00", "deadline": FUTURE, "area": "MG Road",
            "location": "12 Secret Lane", "lat": "12.971234", "lng": "77.594567",
            "allergens": "Milk", "condition_confirmed": "1", **changes}


def give(donor, **changes):
    response = donor.post("/api/listings", donation(**changes))
    assert response.status_code == 201, response.get_json()
    return response.get_json()["id"]


def accept(ngo, listing_id, portions=10, answer="AB3CD", **changes):
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(captcha, "new_text", lambda: "AB3CD")
        image = ngo.get("/api/captcha").get_json() or {}
    data = {"portions": portions, "contact_name": "Asha", "contact_phone": "9876543210",
            "captcha_id": image.get("id", ""), "captcha_answer": answer, **changes}
    return ngo.post(f"/api/listings/{listing_id}/orders", data)


def row(app, listing_id):
    return sql(app, "SELECT remaining, status FROM listings WHERE id = ?", (listing_id,))[0]


def pickup_code(app, order_id):
    return sql(app, "SELECT pickup_code FROM orders WHERE id = ?", (order_id,))[0][0]


def test_full_donation_flow(app, admin, donor, ngo):
    listing = give(donor)
    placed = accept(ngo, listing, portions=4).get_json()
    assert re.fullmatch(r"ORD-[0-9A-F]{8}", placed["ref_id"])
    code = pickup_code(app, placed["id"])
    assert code in ngo.get(f"/donation/{listing}").get_data(as_text=True)
    assert code not in donor.get(f"/donation/{listing}").get_data(as_text=True)
    wrong = "100000" if code != "100000" else "100001"
    assert donor.post(f"/api/orders/{placed['id']}/pickup", {"code": wrong}).status_code == 400
    done = donor.post(f"/api/orders/{placed['id']}/pickup", {"code": code})
    assert re.fullmatch(r"PICK-[0-9A-F]{8}", done.get_json()["pickup_ref"])
    assert donor.post(f"/api/orders/{placed['id']}/pickup", {"code": code}).status_code == 409
    assert row(app, listing) == (6, "available")
    assert ngo.get("/api/stats").get_json()["rescued"] == 4


def test_passwords_are_hashed_and_login_checked(app, donor):
    stored = sql(app, "SELECT password_hash FROM users WHERE id = ?", (donor.id,))[0][0]
    assert PASSWORD not in stored
    assert User(app).login("donor@example.com", "wrong-password").status_code == 401
    assert User(app).login("donor@example.com").status_code == 302
    assert User(app).post("/register", {"role": "admin", "name": "x", "email": "x@y.com"}).status_code == 400


def test_login_does_not_redirect_to_other_sites(app, donor):
    for target in ["//evil.com", "https://evil.com", "/\\evil.com"]:
        response = User(app).post(f"/login?next={target}", {"email": "donor@example.com", "password": PASSWORD})
        assert "evil" not in response.headers["Location"]


def test_csrf_is_required(app, donor):
    assert donor.client.post("/api/listings", data=donation()).status_code == 400


def test_pages_are_protected(app, admin, donor, ngo):
    visitor = User(app)
    for page in ["/provide", "/agency", "/admin", "/history", "/notifications", "/admin/users"]:
        assert visitor.get(page).status_code == 302, page
    assert donor.get("/agency").status_code == 403
    assert ngo.get("/provide").status_code == 403
    assert ngo.get("/admin").status_code == 403
    assert visitor.post("/api/listings", donation()).status_code == 401
    assert ngo.post("/api/listings", donation()).status_code == 403
    assert donor.post(f"/api/agencies/{ngo.agency}/verify").status_code == 403


def test_every_page_renders_for_every_role(app, admin, donor, ngo):
    listing = give(donor)
    accept(ngo, listing, portions=2)
    pages = {
        admin: ["/admin", "/admin/users", "/admin/donations", "/history", "/history.csv"],
        donor: ["/provide", "/provide/new", "/history", "/history.csv", "/notifications"],
        ngo: ["/agency", "/history", "/history.csv", "/notifications"],
    }
    for user, urls in pages.items():
        for url in urls + ["/", "/find", f"/donation/{listing}"]:
            assert user.get(url).status_code == 200, url
    for url in ["/", "/find", "/login", "/register", f"/donation/{listing}"]:
        assert User(app).get(url).status_code == 200, url


def test_address_and_phone_are_private(app, admin, donor, ngo):
    listing = give(donor)
    for viewer in [User(app), ngo]:
        for url in ["/find", f"/donation/{listing}", "/api/listings"]:
            text = viewer.get(url).get_data(as_text=True)
            assert "Secret Lane" not in text and "12.971234" not in text, url
    accept(ngo, listing, portions=1)
    assert "Secret Lane" in ngo.get(f"/donation/{listing}").get_data(as_text=True)
    other = make_ngo(app, admin, "other@example.com")
    assert "Secret Lane" not in other.get(f"/donation/{listing}").get_data(as_text=True)


def test_unverified_ngo_cannot_accept(app, donor):
    listing = give(donor)
    pending = register(app, "ngo", "new@example.com")
    assert accept(pending, listing).status_code == 403


def test_two_ngos_cannot_take_the_same_food(app, admin, donor, ngo):
    listing = give(donor)
    other = make_ngo(app, admin, "other@example.com")
    assert accept(ngo, listing, portions=11).status_code == 409
    assert accept(ngo, listing).status_code == 201
    assert accept(other, listing, portions=1).status_code == 409
    assert row(app, listing) == (0, "accepted")


@pytest.mark.parametrize("answer", ["ZZZZZ", ""])
def test_wrong_captcha_blocks_acceptance(app, donor, ngo, answer):
    listing = give(donor)
    assert accept(ngo, listing, answer=answer).status_code == 400
    assert row(app, listing) == (10, "available")


def test_turnstile_is_checked_on_the_server(app, donor, ngo, monkeypatch):
    listing = give(donor)
    app.config.update(TURNSTILE_SITE_KEY="public", TURNSTILE_SECRET_KEY="s3cret")
    monkeypatch.setattr(captcha.urllib.request, "urlopen",
                        lambda url, body, timeout: io.BytesIO(json.dumps({"success": False}).encode()))
    assert accept(ngo, listing, captcha_token="bad").status_code == 400
    assert "s3cret" not in ngo.get(f"/donation/{listing}").get_data(as_text=True)


def test_expired_food_cannot_be_accepted(app, donor, ngo):
    listing = give(donor)
    sql(app, "UPDATE listings SET deadline = '2000-01-01T00:00:00Z'")
    assert accept(ngo, listing).status_code == 410
    assert row(app, listing) == (10, "expired")


@pytest.mark.parametrize("changes", [
    {"deadline": "2000-01-01T10:00"}, {"quantity": "0"}, {"food": ""}, {"category": "nothing"},
    {"condition_confirmed": ""}, {"prepared_at": ""}, {"lat": "500"}, {"area": ""}])
def test_bad_donations_are_rejected(donor, changes):
    assert donor.post("/api/listings", donation(**changes)).status_code == 400


def test_repeat_submit_creates_one_donation(app, donor):
    first = donor.post("/api/listings", donation(submit_key="abc"))
    second = donor.post("/api/listings", donation(submit_key="abc"))
    assert first.get_json()["id"] == second.get_json()["id"]
    assert sql(app, "SELECT COUNT(*) FROM listings") == [(1,)]


def test_photo_upload(app, donor):
    picture = io.BytesIO()
    Image.new("RGB", (20, 20), "green").save(picture, "PNG")
    picture.seek(0)
    listing = give(donor, photo=(picture, "food.png"))
    assert sql(app, "SELECT image FROM listings WHERE id = ?", (listing,))[0][0].endswith(".jpg")
    fake = donor.post("/api/listings", donation(photo=(io.BytesIO(b"<script>"), "bad.png")))
    assert fake.status_code == 400


def test_edit_and_cancel_rules(app, admin, donor, ngo):
    listing = give(donor)
    stranger = register(app, "donor", "second@example.com")
    assert stranger.post(f"/api/listings/{listing}/edit", donation()).status_code == 404
    assert stranger.post(f"/api/listings/{listing}/cancel").status_code == 404
    assert donor.post(f"/api/listings/{listing}/edit", donation(quantity="20")).status_code == 200
    order = accept(ngo, listing, portions=5).get_json()["id"]
    assert donor.post(f"/api/listings/{listing}/edit", donation()).status_code == 409
    assert donor.post(f"/api/listings/{listing}/cancel").status_code == 200
    assert sql(app, "SELECT status FROM orders WHERE id = ?", (order,)) == [("cancelled",)]
    assert accept(ngo, listing).status_code == 409


def test_ngo_cancel_returns_portions(app, admin, donor, ngo):
    listing = give(donor)
    order = accept(ngo, listing).get_json()["id"]
    other = make_ngo(app, admin, "other@example.com")
    assert other.post(f"/api/orders/{order}/cancel").status_code == 404
    assert ngo.post(f"/api/orders/{order}/cancel").status_code == 200
    assert row(app, listing) == (10, "available")


def test_notifications_and_matching(app, admin, donor):
    near = make_ngo(app, admin, "near@example.com", lat="12.97", lng="77.59")
    far = make_ngo(app, admin, "far@example.com", lat="28.61", lng="77.20")
    vegan = make_ngo(app, admin, "vegan@example.com", food_pref="vegan")
    listing = give(donor)

    def messages(user):
        return sql(app, "SELECT message FROM notifications WHERE user_id = ?", (user.id,))

    assert any("New donation" in m for (m,) in messages(near))
    assert not any("New donation" in m for (m,) in messages(far) + messages(vegan))
    assert "Veg biryani" in near.get("/agency").get_data(as_text=True)
    accept(near, listing, portions=1)
    assert any("accepted" in m for (m,) in messages(donor))
    assert near.get("/api/notifications/unread").get_json()["count"] > 0
    near.get("/notifications")
    assert near.get("/api/notifications/unread").get_json()["count"] == 0


def test_filters(app, donor):
    give(donor)
    give(donor, food="Bread", category="bakery", food_type="vegan", deadline="2999-02-01T10:00")
    visitor = User(app)

    def names(query):
        return [x["food"] for x in visitor.get("/api/listings?" + query).get_json()["items"]]

    assert names("food_type=vegan") == ["Bread"]
    assert names("category=cooked") == ["Veg biryani"]
    assert names("q=brea") == ["Bread"]
    assert names("urgency=2") == []


def test_blocked_user_is_signed_out(app, admin, donor):
    assert admin.post(f"/api/users/{donor.id}/block").status_code == 200
    assert donor.get("/provide").status_code == 302
    assert User(app).login("donor@example.com").status_code == 403


def test_csv_export_is_safe_and_limited_to_owner(app, donor):
    give(donor, food="=1+1")
    assert "'=1+1" in donor.get("/history.csv").get_data(as_text=True)
    other = register(app, "donor", "second@example.com")
    assert "=1+1" not in other.get("/history.csv").get_data(as_text=True)


def test_rate_limit(app, donor):
    app.config["RATE"] = 2
    app.extensions.pop("hits", None)
    codes = [donor.post("/api/listings", donation()).status_code for _ in range(3)]
    assert codes == [201, 201, 429]


def test_old_database_is_upgraded_without_losing_records(tmp_path):
    path = str(tmp_path / "old.db")
    db = sqlite3.connect(path)
    db.executescript("""
        CREATE TABLE agencies (id INTEGER PRIMARY KEY, name TEXT NOT NULL, verified INTEGER DEFAULT 0);
        CREATE TABLE listings (id INTEGER PRIMARY KEY, food TEXT NOT NULL, quantity INTEGER NOT NULL,
            provider TEXT, location TEXT, lat REAL, lng REAL, prepared_at TEXT, deadline TEXT NOT NULL,
            status TEXT DEFAULT 'available', agency_id INTEGER, picked_at TEXT, pickup_code TEXT);
        INSERT INTO agencies VALUES (1, 'Old Kitchen', 1);
        INSERT INTO listings (food, quantity, deadline, status, agency_id) VALUES
            ('Open', 5, '2999-01-01T20:30', 'available', NULL),
            ('Claimed', 7, '2999-01-01T20:30', 'accepted', 1);
    """)
    db.close()
    init_db(path, "Asia/Kolkata")
    init_db(path, "Asia/Kolkata")
    db = sqlite3.connect(path)
    assert db.execute("SELECT food, remaining FROM listings").fetchall() == [("Open", 5), ("Claimed", 0)]
    assert db.execute("SELECT portions, status FROM orders").fetchall() == [(7, "placed")]
    assert db.execute("SELECT deadline FROM listings").fetchone() == ("2999-01-01T15:00:00Z",)
    db.close()
    assert len(list(tmp_path.glob("old.db.backup-*"))) == 1
