"""User accounts: worker / manager / admin logins, login limits and Traccar keys.

Every function takes an open database connection, so nothing here depends on Flask's request.
"""

import secrets
import time

from werkzeug.security import check_password_hash, generate_password_hash

ROLES = ("worker", "manager", "admin")
DEFAULT_ADMIN_PASSWORD = "admin123"
MIN_PASSWORD = 8
MAX_FAILURES = 5              # wrong passwords allowed for one username ...
FAILURE_WINDOW_S = 15 * 60    # ... within this many seconds
_DUMMY_HASH = generate_password_hash(secrets.token_hex(16))

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE COLLATE NOCASE,
    name TEXT NOT NULL,
    role TEXT NOT NULL CHECK (role IN ('worker', 'manager', 'admin')),
    password_hash TEXT NOT NULL,
    device TEXT COLLATE NOCASE,               -- the vehicle / name this worker is tracked as
    traccar_key TEXT UNIQUE,                  -- personal key for the Traccar phone app
    active INTEGER NOT NULL DEFAULT 1,
    session_version INTEGER NOT NULL DEFAULT 1,  -- goes up to log the user out everywhere
    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
CREATE UNIQUE INDEX IF NOT EXISTS idx_user_device ON users(device) WHERE active = 1 AND device IS NOT NULL;
CREATE TABLE IF NOT EXISTS login_failures (username TEXT NOT NULL COLLATE NOCASE, at REAL NOT NULL);
CREATE INDEX IF NOT EXISTS idx_failures ON login_failures(username, at);
"""


class AccountError(ValueError):
    """A problem that can be shown to the person using the page."""


def new_password():
    """10 random characters without look-alikes (no 0/o or 1/l)."""
    return "".join(secrets.choice("abcdefghjkmnpqrstuvwxyz23456789") for _ in range(10))


def check_new_password(password):
    if len(password) < MIN_PASSWORD:
        raise AccountError(f"The password needs at least {MIN_PASSWORD} characters")


def ensure_admin(conn, password):
    """Create the first admin. After that the password lives (hashed) in the database, with one
    exception: an admin still on the public default password is moved to the configured one."""
    admin = conn.execute("SELECT * FROM users WHERE username = 'admin'").fetchone()
    if not conn.execute("SELECT 1 FROM users WHERE role = 'admin'").fetchone():
        conn.execute("INSERT OR IGNORE INTO users (username, name, role, password_hash) VALUES ('admin', 'Admin', 'admin', ?)",
                     (generate_password_hash(password),))
    elif admin and password != DEFAULT_ADMIN_PASSWORD and check_password_hash(admin["password_hash"], DEFAULT_ADMIN_PASSWORD):
        set_password(conn, admin["id"], password)


def uses_default_password(conn):
    row = conn.execute("SELECT password_hash FROM users WHERE username = 'admin' AND active = 1").fetchone()
    return bool(row) and check_password_hash(row["password_hash"], DEFAULT_ADMIN_PASSWORD)


def login(conn, username, password):
    """Returns the user row, or None for a wrong login. Raises AccountError when there were too many tries.
    The try is written down BEFORE the password is checked, so parallel guesses are counted too."""
    username, now = username.strip()[:60], time.time()
    conn.execute("DELETE FROM login_failures WHERE at < ?", (now - FAILURE_WINDOW_S,))
    failures = conn.execute("SELECT COUNT(*) FROM login_failures WHERE username = ?", (username,)).fetchone()[0]
    if failures >= MAX_FAILURES:
        conn.commit()
        raise AccountError(f"Too many wrong passwords. Try again in {FAILURE_WINDOW_S // 60} minutes")
    conn.execute("INSERT INTO login_failures (username, at) VALUES (?, ?)", (username, now))
    conn.commit()
    user = conn.execute("SELECT * FROM users WHERE username = ? AND active = 1", (username,)).fetchone()
    # check a dummy hash for unknown names, so the reply time doesn't reveal which usernames exist
    ok = check_password_hash(user["password_hash"] if user else _DUMMY_HASH, password)
    if not (user and ok):
        return None
    conn.execute("DELETE FROM login_failures WHERE username = ?", (username,))
    conn.commit()
    return user


def add_user(conn, username, name, role, device=None, password=None):
    """Create a user and return (id, password)."""
    username, name = username.strip(), " ".join(name.split())[:60]
    if not (3 <= len(username) <= 30 and username.isascii() and username.replace(".", "").replace("_", "").isalnum()):
        raise AccountError("The username needs 3-30 letters, digits, dots or underscores")
    if not name:
        raise AccountError("The name is missing")
    if role not in ROLES:
        raise AccountError("Unknown role")
    if role == "worker" and not device:
        raise AccountError("A worker needs a vehicle / tracking name")
    password = password or new_password()
    check_new_password(password)
    if conn.execute("SELECT 1 FROM users WHERE username = ?", (username,)).fetchone():
        raise AccountError("That username is already taken")
    device = device if role == "worker" else None
    check_device_free(conn, device)
    cur = conn.execute(
        "INSERT INTO users (username, name, role, password_hash, device, traccar_key) VALUES (?, ?, ?, ?, ?, ?)",
        (username, name, role, generate_password_hash(password), device, secrets.token_hex(16) if device else None))
    return cur.lastrowid, password


def check_device_free(conn, device, except_id=0):
    row = conn.execute("SELECT name FROM users WHERE device = ? AND active = 1 AND id != ?", (device, except_id)).fetchone()
    if row:
        raise AccountError(f"{row['name']} already uses that vehicle / tracking name")


def set_password(conn, user_id, password):
    """Also logs the user out on every phone and computer, and clears a login block."""
    check_new_password(password)
    conn.execute("UPDATE users SET password_hash = ?, session_version = session_version + 1 WHERE id = ?",
                 (generate_password_hash(password), user_id))
    conn.execute("DELETE FROM login_failures WHERE username = (SELECT username FROM users WHERE id = ?)", (user_id,))
