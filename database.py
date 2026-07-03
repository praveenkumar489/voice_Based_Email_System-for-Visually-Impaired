"""
Simple JSON-file-based user database.
Stores users in  backend/users.json  with the structure:
{
    "username": {
        "password": "12",          # voice-spoken digits
        "gmail": ""                # filled after OAuth
    },
    ...
}
"""

import os
import json
import threading

_DB_PATH = os.path.join(os.path.dirname(__file__), "users.json")
_lock = threading.Lock()


def _load_db():
    """Load all users from disk."""
    if not os.path.exists(_DB_PATH):
        return {}
    try:
        with open(_DB_PATH, "r", encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, IOError):
        return {}


def _save_db(db):
    """Write all users to disk."""
    with open(_DB_PATH, "w", encoding="utf-8") as f:
        json.dump(db, f, indent=2, ensure_ascii=False)


# ── public API ──────────────────────────────────────


def user_exists(username: str) -> bool:
    with _lock:
        return username.lower() in _load_db()


def get_user(username: str):
    """Return user dict or None."""
    with _lock:
        return _load_db().get(username.lower())


def register_user(username: str, password: str) -> bool:
    """
    Create a new user.  Returns True on success, False if username already taken.
    """
    username = username.lower().strip()
    with _lock:
        db = _load_db()
        if username in db:
            return False
        db[username] = {"password": password, "gmail": ""}
        _save_db(db)
    print(f"[db] Registered new user: {username}")
    return True


def update_user_gmail(username: str, gmail: str):
    """Store the Gmail address after OAuth."""
    username = username.lower()
    with _lock:
        db = _load_db()
        if username in db:
            db[username]["gmail"] = gmail
            _save_db(db)


def check_password(username: str, password: str) -> bool:
    """Verify password for a user."""
    user = get_user(username)
    if user is None:
        return False
    return user["password"] == password


def get_all_users():
    """Return the full users dict (admin/debug)."""
    with _lock:
        return _load_db()
