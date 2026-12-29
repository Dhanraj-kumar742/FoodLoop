import base64
import hashlib
import io
import json
import random
import secrets
import time
import urllib.parse
import urllib.request

from flask import current_app, request
from PIL import Image, ImageDraw, ImageFont

from database import execute, one
from security import error

TURNSTILE_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
LETTERS = "ACDEFGHJKMNPQRTUVWXY34679"
WRONG = "CAPTCHA check failed or expired. Please complete the new one."


def use_turnstile():
    return bool(current_app.config["TURNSTILE_SITE_KEY"] and current_app.config["TURNSTILE_SECRET_KEY"])


def new_text():
    return "".join(secrets.choice(LETTERS) for i in range(5))


def hash_answer(captcha_id, answer):
    return hashlib.sha256((captcha_id + ":" + answer.strip().upper()).encode()).hexdigest()


def make_image(text):
    image = Image.new("RGB", (220, 72), "#F8FAF5")
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=40)
    for position, letter in enumerate(text):
        tile = Image.new("RGBA", (48, 60), (0, 0, 0, 0))
        ImageDraw.Draw(tile).text((8, 6), letter, font=font, fill="#17251C")
        tile = tile.rotate(random.uniform(-25, 25), resample=Image.BICUBIC)
        image.paste(tile, (8 + position * 41, random.randint(2, 12)), tile)
    for i in range(5):
        points = [(random.randint(0, 220), random.randint(0, 72)) for p in range(2)]
        draw.line(points, fill="#14532D", width=1)
    for i in range(250):
        draw.point((random.randint(0, 219), random.randint(0, 71)), fill="#14532D")
    buffer = io.BytesIO()
    image.save(buffer, "PNG")
    return "data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode()


def create():
    captcha_id = secrets.token_urlsafe(16)
    text = new_text()
    execute("DELETE FROM captchas WHERE expires < ?", (time.time(),))
    execute("INSERT INTO captchas VALUES (?, ?, ?)",
            (captcha_id, hash_answer(captcha_id, text), time.time() + 300))
    return captcha_id, make_image(text)


def check(data):
    """Return None when the CAPTCHA is correct, otherwise an error response."""
    if use_turnstile():
        return check_turnstile(data)
    captcha_id = str(data.get("captcha_id", ""))
    answer = str(data.get("captcha_answer", ""))
    if not captcha_id or not answer.strip():
        return error("Complete the CAPTCHA before accepting.")
    row = one("SELECT * FROM captchas WHERE id = ?", (captcha_id,))
    used = execute("DELETE FROM captchas WHERE id = ?", (captcha_id,)).rowcount
    if not used or row["expires"] < time.time() or row["answer_hash"] != hash_answer(captcha_id, answer):
        return error(WRONG)
    return None


def check_turnstile(data):
    token = str(data.get("cf-turnstile-response") or data.get("captcha_token") or "")
    if not token or len(token) > 2048:
        return error("Complete the CAPTCHA before accepting.")
    body = urllib.parse.urlencode({"secret": current_app.config["TURNSTILE_SECRET_KEY"],
                                   "response": token,
                                   "remoteip": request.remote_addr or ""}).encode()
    try:
        with urllib.request.urlopen(TURNSTILE_URL, body, timeout=6) as response:
            passed = json.load(response).get("success") is True
    except Exception:
        return error("CAPTCHA service is unreachable. Please try again shortly.", 503)
    return None if passed else error(WRONG)
