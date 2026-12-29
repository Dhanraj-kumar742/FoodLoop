import os
import secrets

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def load_env_file(path=os.path.join(BASE_DIR, ".env")):
    if not os.path.exists(path):
        return
    with open(path, encoding="utf-8") as file:
        for line in file:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip().strip("\"'")
            if value and not value.startswith("replace-with") and key not in os.environ:
                os.environ[key] = value


def get_secret_key():
    # every server worker must use the same key, so it is saved in a file
    if os.environ.get("FOODLOOP_SECRET_KEY"):
        return os.environ["FOODLOOP_SECRET_KEY"]
    path = os.path.join(BASE_DIR, ".secret_key")
    try:
        with open(path, "x", encoding="utf-8") as file:
            file.write(secrets.token_hex(32))
    except FileExistsError:
        pass
    with open(path, encoding="utf-8") as file:
        return file.read().strip()


def read_settings():
    on_render = os.environ.get("RENDER") == "true"
    return {
        "SECRET_KEY": get_secret_key(),
        "DB": os.environ.get("FOODLOOP_DB", os.path.join(BASE_DIR, "foodloop.db")),
        "UPLOAD_DIR": os.path.join(BASE_DIR, "static", "uploads"),
        "RATE": int(os.environ.get("FOODLOOP_RATE", "20")),
        "APP_TZ": os.environ.get("FOODLOOP_TZ", "Asia/Kolkata"),
        "ON_RENDER": on_render,
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": on_render or os.environ.get("FOODLOOP_HTTPS") == "1",
        "PERMANENT_SESSION_LIFETIME": 8 * 60 * 60,
        "MAX_CONTENT_LENGTH": 6 * 1024 * 1024,
        "ADMIN_EMAIL": os.environ.get("FOODLOOP_ADMIN_EMAIL", "").strip().lower(),
        "ADMIN_PASSWORD": os.environ.get("FOODLOOP_ADMIN_PASSWORD", ""),
        "CONTACT_EMAIL": os.environ.get("FOODLOOP_CONTACT_EMAIL", ""),
        "GOOGLE_MAPS_API_KEY": os.environ.get("GOOGLE_MAPS_API_KEY", ""),
        "TURNSTILE_SITE_KEY": os.environ.get("TURNSTILE_SITE_KEY", ""),
        "TURNSTILE_SECRET_KEY": os.environ.get("TURNSTILE_SECRET_KEY", ""),
    }
