import os
import sys
import tempfile

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# importing app builds the real app once, so point it at a throwaway database first
os.environ["FOODLOOP_DB"] = os.path.join(tempfile.mkdtemp(), "import.db")
for name in ("TURNSTILE_SITE_KEY", "TURNSTILE_SECRET_KEY", "GOOGLE_MAPS_API_KEY",
             "FOODLOOP_ADMIN_EMAIL", "FOODLOOP_ADMIN_PASSWORD", "GEMINI_API_KEY"):
    os.environ[name] = ""
os.environ["FOODLOOP_TZ"] = "Asia/Kolkata"
os.environ["FOODLOOP_SECRET_KEY"] = "test-secret"


@pytest.fixture()
def app(tmp_path):
    from app import create_app
    return create_app({"DB": str(tmp_path / "test.db"), "UPLOAD_DIR": str(tmp_path / "uploads"),
                       "RATE": 1000, "TESTING": True, "ADMIN_EMAIL": "admin@example.com",
                       "ADMIN_PASSWORD": "admin-password"})
