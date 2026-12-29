import os
import secrets
import sqlite3
from datetime import datetime

from flask import current_app, g

from timeutil import now, to_utc

SCHEMA = """
CREATE TABLE IF NOT EXISTS agencies (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL, verified INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS listings (
    id INTEGER PRIMARY KEY, food TEXT NOT NULL, quantity INTEGER NOT NULL,
    provider TEXT, location TEXT, lat REAL, lng REAL, prepared_at TEXT, deadline TEXT NOT NULL,
    status TEXT DEFAULT 'available', agency_id INTEGER, picked_at TEXT);
CREATE TABLE IF NOT EXISTS orders (
    id INTEGER PRIMARY KEY, ref_id TEXT, listing_id INTEGER NOT NULL, agency_id INTEGER NOT NULL,
    portions INTEGER NOT NULL, contact_name TEXT, contact_phone TEXT, notes TEXT DEFAULT '',
    status TEXT DEFAULT 'placed', created_at TEXT, collected_at TEXT, pickup_ref TEXT);
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY, ref_id TEXT UNIQUE, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL, role TEXT NOT NULL CHECK (role IN ('donor', 'ngo', 'admin')),
    phone TEXT DEFAULT '', address TEXT DEFAULT '', lat REAL, lng REAL,
    food_pref TEXT DEFAULT 'any', blocked INTEGER DEFAULT 0, agency_id INTEGER, created_at TEXT);
CREATE TABLE IF NOT EXISTS notifications (
    id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL, message TEXT NOT NULL, link TEXT,
    created_at TEXT, is_read INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS captchas (
    id TEXT PRIMARY KEY, answer_hash TEXT NOT NULL, expires REAL NOT NULL);
CREATE TABLE IF NOT EXISTS idempotency (key TEXT PRIMARY KEY, listing_id INTEGER);
CREATE INDEX IF NOT EXISTS idx_listings_status_deadline ON listings (status, deadline);
CREATE INDEX IF NOT EXISTS idx_orders_listing ON orders (listing_id);
CREATE INDEX IF NOT EXISTS idx_notifications_user ON notifications (user_id, is_read);
"""

NEW_COLUMNS = {
    "listings": {
        "image": "TEXT", "food_type": "TEXT DEFAULT 'vegetarian'", "allergens": "TEXT DEFAULT ''",
        "storage": "TEXT DEFAULT ''", "condition_confirmed": "INTEGER DEFAULT 0",
        "pickup_code": "TEXT", "ref_id": "TEXT", "remaining": "INTEGER", "donor_id": "INTEGER",
        "category": "TEXT DEFAULT 'other'", "description": "TEXT DEFAULT ''",
        "instructions": "TEXT DEFAULT ''", "quantity_note": "TEXT DEFAULT ''",
        "area": "TEXT DEFAULT ''", "created_at": "TEXT", "reminded": "INTEGER DEFAULT 0",
    },
    "orders": {"user_id": "INTEGER", "pickup_code": "TEXT"},
    "agencies": {"ref_id": "TEXT"},
}


def connection():
    if "db" not in g:
        g.db = sqlite3.connect(current_app.config["DB"], timeout=10)
        g.db.row_factory = sqlite3.Row
    return g.db


def close_connection(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def select(sql, values=()):
    return [dict(row) for row in connection().execute(sql, values).fetchall()]


def one(sql, values=()):
    rows = select(sql, values)
    return rows[0] if rows else None


def number(sql, values=()):
    return connection().execute(sql, values).fetchone()[0] or 0


def execute(sql, values=()):
    cursor = connection().execute(sql, values)
    connection().commit()
    return cursor


def new_ref(prefix):
    return prefix + "-" + secrets.token_hex(4).upper()


def new_pickup_code():
    return str(secrets.randbelow(900000) + 100000)


def set_ref(db, table, column, prefix, row_id):
    for attempt in range(10):
        ref = new_ref(prefix)
        try:
            db.execute(f"UPDATE {table} SET {column} = ? WHERE id = ?", (ref, row_id))
            return ref
        except sqlite3.IntegrityError:
            pass
    raise RuntimeError("Could not create a unique reference ID.")


def get_columns(db, table):
    return [row[1] for row in db.execute(f"PRAGMA table_info({table})")]


def backup_old_database(path):
    if not os.path.exists(path):
        return
    db = sqlite3.connect(path)
    columns = get_columns(db, "listings")
    if columns and "donor_id" not in columns:
        copy = sqlite3.connect(path + ".backup-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
        db.backup(copy)
        copy.close()
    db.close()


def init_db(path, app_tz):
    """Create tables and upgrade older databases without deleting anything."""
    backup_old_database(path)
    db = sqlite3.connect(path, timeout=10)
    try:
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        for table, columns in NEW_COLUMNS.items():
            existing = get_columns(db, table)
            for name, column_type in columns.items():
                if name not in existing:
                    db.execute(f"ALTER TABLE {table} ADD COLUMN {name} {column_type}")
        for table, column in [("listings", "ref_id"), ("orders", "ref_id"),
                              ("orders", "pickup_ref"), ("agencies", "ref_id")]:
            db.execute(f"CREATE UNIQUE INDEX IF NOT EXISTS uq_{table}_{column} ON {table} ({column})")
        upgrade_old_rows(db, app_tz)
        db.commit()
    finally:
        db.close()


def upgrade_old_rows(db, app_tz):
    for column in ["deadline", "prepared_at", "picked_at"]:
        sql = f"SELECT id, {column} FROM listings WHERE {column} != '' AND {column} NOT LIKE '%Z'"
        for row_id, value in db.execute(sql).fetchall():
            try:
                db.execute(f"UPDATE listings SET {column} = ? WHERE id = ?",
                           (to_utc(value, app_tz), row_id))
            except ValueError:
                pass

    old_claims = db.execute("""SELECT id, agency_id, quantity, status, picked_at FROM listings
        WHERE remaining IS NULL AND status IN ('accepted', 'picked_up')
        AND agency_id IS NOT NULL""").fetchall()
    for listing_id, agency_id, quantity, status, picked_at in old_claims:
        done = status == "picked_up"
        cursor = db.execute("""INSERT INTO orders
            (listing_id, agency_id, portions, status, created_at, collected_at)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (listing_id, agency_id, quantity, "collected" if done else "placed", now(), picked_at))
        if done:
            set_ref(db, "orders", "pickup_ref", "PICK", cursor.lastrowid)

    db.execute("""UPDATE listings SET remaining = 0
        WHERE remaining IS NULL AND status IN ('accepted', 'picked_up')""")
    db.execute("UPDATE listings SET remaining = quantity WHERE remaining IS NULL")

    for (row_id,) in db.execute(
            "SELECT id FROM orders WHERE status = 'placed' AND pickup_code IS NULL").fetchall():
        db.execute("UPDATE orders SET pickup_code = ? WHERE id = ?", (new_pickup_code(), row_id))
    for table, prefix in [("listings", "FOOD"), ("orders", "ORD"), ("agencies", "AGY")]:
        for (row_id,) in db.execute(f"SELECT id FROM {table} WHERE ref_id IS NULL").fetchall():
            set_ref(db, table, "ref_id", prefix, row_id)
