"""Geotag Tracking System - a Flask web app.

* Live vehicle tracking: the field person's phone opens /track, taps "Start day", and the phone
  sends its GPS position every few seconds until "End day". The manager watches /live and
  reads the daily report at /report (start, end, km, stops, visits, route).
* Photo geotags: upload photos and the GPS position hidden in each photo is pinned on a map (/photos).
"""

import csv
import io
import json
import os
import secrets
import sqlite3
import uuid
from datetime import date, datetime, timedelta
from functools import wraps
from zoneinfo import ZoneInfo

import click
from flask import (Flask, Response, abort, g, jsonify, redirect, render_template, request,
                   send_from_directory, session, url_for)
from werkzeug.utils import secure_filename

import accounts
import trust
from accounts import AccountError
from geotag import read_geotag
from tracking import clean, geofence_visits, haversine_m, summarize

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.environ.get("UPLOAD_DIR", os.path.join(BASE_DIR, "uploads"))
DB_PATH = os.environ.get("DB_PATH", os.path.join(BASE_DIR, "geotag.db"))
ALLOWED_EXT = {".jpg", ".jpeg", ".tif", ".tiff", ".png", ".webp", ".heic"}

# ---- settings (change these with environment variables when you host it) ----
ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD", accounts.DEFAULT_ADMIN_PASSWORD)  # first login of "admin"
TZ = ZoneInfo(os.environ.get("APP_TZ", "Asia/Kolkata"))
ONLINE_WINDOW = timedelta(minutes=3)   # no update for longer than this -> "offline"
TRIP_GRACE = timedelta(minutes=5)      # phone and server clocks may differ by this much
MAX_AGE = timedelta(days=7)            # older than this is refused


def _secret_key():
    if os.environ.get("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = os.path.join(BASE_DIR, ".secret_key")
    if not os.path.exists(path):
        with open(path, "w") as f:
            f.write(secrets.token_hex(32))
    with open(path) as f:
        return f.read().strip()


app = Flask(__name__)
app.config.update(
    MAX_CONTENT_LENGTH=50 * 1024 * 1024,
    SECRET_KEY=_secret_key(),
    PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    SESSION_COOKIE_SAMESITE="Lax",
)


# ---------------------------------------------------------------- time helpers
def now_local():
    return datetime.now(TZ).replace(tzinfo=None, microsecond=0)


def iso(dt):
    return dt.isoformat() if dt else None


def parse_iso(text):
    return datetime.fromisoformat(text) if text else None


def time_from_client(ts_ms):
    """Phone time (milliseconds since 1970) -> local datetime. Falls back to now if missing or odd."""
    now = now_local()
    try:
        t = datetime.fromtimestamp(float(ts_ms) / 1000, TZ).replace(tzinfo=None, microsecond=0)
    except (TypeError, ValueError, OverflowError, OSError):
        return now
    if t > now + timedelta(minutes=5) or t < now - MAX_AGE:
        return now
    return t


# ---------------------------------------------------------------- database
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def backup_before_upgrade():
    """Copy an existing database once, before its first upgrade to the version with user accounts."""
    if not os.path.exists(DB_PATH) or os.path.exists(DB_PATH + ".before-accounts"):
        return
    src = sqlite3.connect(DB_PATH)
    if (src.execute("SELECT 1 FROM sqlite_master WHERE name = 'trips'").fetchone()
            and src.execute("PRAGMA user_version").fetchone()[0] < 1):
        dst = sqlite3.connect(DB_PATH + ".before-accounts")
        src.backup(dst)
        dst.close()
    src.close()


def init_db():
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    backup_before_upgrade()
    with db() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS points (          -- photo pins, check-ins and visits
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source TEXT NOT NULL,                     -- 'photo', 'checkin', 'visit', 'start' or 'end'
                device TEXT NOT NULL,
                label TEXT,
                lat REAL NOT NULL, lon REAL NOT NULL,
                altitude REAL, accuracy REAL,
                filename TEXT,
                recorded_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS trips (           -- one row per Start day ... End day
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device TEXT NOT NULL,
                started_at TEXT NOT NULL,
                ended_at TEXT,                            -- NULL while the trip is running
                start_lat REAL, start_lon REAL,
                end_lat REAL, end_lon REAL,
                distance_km REAL,
                start_photo TEXT, end_photo TEXT          -- proof photos taken at Start / End day
            );
            CREATE TABLE IF NOT EXISTS locations (       -- the live GPS stream
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                device TEXT NOT NULL,
                trip_id INTEGER,
                lat REAL NOT NULL, lon REAL NOT NULL,
                accuracy REAL, speed REAL, heading REAL, altitude REAL, battery REAL,
                recorded_at TEXT NOT NULL,                -- when the phone took the fix
                received_at TEXT NOT NULL                 -- when the server got it
            );
            CREATE TABLE IF NOT EXISTS clients (         -- places to visit, each with a circle (geofence)
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                lat REAL NOT NULL, lon REAL NOT NULL,
                radius_m REAL NOT NULL DEFAULT 150
            );
            CREATE TABLE IF NOT EXISTS fuel_rates (device TEXT PRIMARY KEY, rate REAL NOT NULL);  -- rupees per km
            CREATE TABLE IF NOT EXISTS sent_events (id TEXT PRIMARY KEY, at TEXT NOT NULL, response TEXT);  -- see phone_action
            CREATE TABLE IF NOT EXISTS day_cache (       -- calculated results; safe to delete
                kind TEXT, device TEXT, day TEXT, signature TEXT NOT NULL, result TEXT NOT NULL,
                PRIMARY KEY (kind, device, day)
            );
            CREATE INDEX IF NOT EXISTS idx_points_device_time ON points(device, recorded_at);
            CREATE INDEX IF NOT EXISTS idx_loc_device_time ON locations(device, recorded_at);
            CREATE INDEX IF NOT EXISTS idx_trip_device ON trips(device, ended_at);
            """
        )
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(points)")}
        if "exif_gap_m" not in cols:  # added later: metres between live GPS and the photo's own geotag
            conn.execute("ALTER TABLE points ADD COLUMN exif_gap_m REAL")
        if "received_at" not in cols:  # later than recorded_at when the phone had no internet
            conn.execute("ALTER TABLE points ADD COLUMN received_at TEXT")
        conn.executescript(accounts.SCHEMA)
        for table in ("trips", "locations", "points"):   # which login recorded the row (NULL = before accounts)
            if "user_id" not in {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN user_id INTEGER REFERENCES users(id)")
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(locations)")}
        for col in ("shake", "turn_a", "turn_b"):   # motion-sensor summary since the previous point (static/motion.js)
            if col not in cols:
                conn.execute(f"ALTER TABLE locations ADD COLUMN {col} REAL")
        if conn.execute("PRAGMA user_version").fetchone()[0] < 1:
            attach_stray_points(conn)
            conn.execute("PRAGMA user_version = 1")
        accounts.ensure_admin(conn, ADMIN_PASSWORD)


def clean_device(name):
    name = " ".join((name or "").split())[:40]
    return name or "default"


def num(value):
    try:
        v = float(value)
        return v if v == v else None   # drop NaN
    except (TypeError, ValueError):
        return None


def valid_latlon(lat, lon):
    return lat is not None and lon is not None and -90 <= lat <= 90 and -180 <= lon <= 180


def request_data():
    """The phone sends JSON, or form-data when a photo is attached."""
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else request.form.to_dict()


def save_proof_photo(conn, device, kind, label, data, at):
    """Save a camera photo taken at Start day / End day / a visit, stamped with the phone's LIVE GPS
    position and the time `at`. If the photo also has its own EXIF geotag, the distance between the two
    is stored too, so the manager can spot an old photo being re-used."""
    f = request.files.get("photo")
    lat, lon = num(data.get("lat")), num(data.get("lon"))
    stored, exif_gap_m = None, None
    if f and f.filename:
        ext = os.path.splitext(secure_filename(f.filename))[1].lower() or ".jpg"
        if ext not in ALLOWED_EXT:
            ext = ".jpg"
        stored = f"{kind}_{uuid.uuid4().hex[:10]}{ext}"
        path = os.path.join(UPLOAD_DIR, stored)
        f.save(path)
        try:
            tag = read_geotag(path)
        except Exception:
            tag = None
        if tag and valid_latlon(lat, lon):
            exif_gap_m = round(haversine_m(lat, lon, tag["lat"], tag["lon"]))
        elif tag and not valid_latlon(lat, lon):
            lat, lon = tag["lat"], tag["lon"]
    if not valid_latlon(lat, lon):
        return None, None
    note = (data.get("note") or "").strip()[:120]
    conn.execute(
        "INSERT INTO points (source, device, label, lat, lon, accuracy, exif_gap_m, filename, recorded_at, received_at, user_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (kind, device, f"{label}: {note}" if note else label, lat, lon, num(data.get("accuracy")),
         exif_gap_m, stored, iso(at), iso(now_local()), g.user["id"]))
    return stored, (lat, lon)


def open_trip(conn, device):
    return conn.execute("SELECT * FROM trips WHERE device = ? AND ended_at IS NULL ORDER BY id DESC LIMIT 1",
                        (device,)).fetchone()


def trip_at(conn, device, t):
    """The trip a GPS point belongs to, judged by when the phone RECORDED it, not when it arrived.
    A point just outside a trip still counts (the two clocks can differ a little)."""
    trips = conn.execute(
        "SELECT * FROM trips WHERE device = ? AND started_at <= ? AND (ended_at IS NULL OR ended_at >= ?)",
        (device, iso(t + TRIP_GRACE), iso(t - TRIP_GRACE))).fetchall()

    def seconds_outside(trip):
        start, end = parse_iso(trip["started_at"]), parse_iso(trip["ended_at"]) or datetime.max
        return max((start - t).total_seconds(), (t - end).total_seconds(), 0)
    return min(trips, key=lambda tr: (seconds_outside(tr), -tr["id"]), default=None)


def attach_stray_points(conn, device=None):
    """Give points without a trip the trip that was running when they were recorded."""
    changed = set()
    for p in conn.execute("SELECT id, device, recorded_at FROM locations WHERE trip_id IS NULL "
                          "AND (? IS NULL OR device = ?)", (device, device)).fetchall():
        trip = trip_at(conn, p["device"], parse_iso(p["recorded_at"]))
        if trip:
            conn.execute("UPDATE locations SET trip_id = ? WHERE id = ?", (trip["id"], p["id"]))
            changed.add(trip["id"])
    refresh_closed_trips(conn, changed)


def refresh_closed_trips(conn, trip_ids):
    """Recalculate the saved km of trips that got points after they had ended."""
    for trip_id in trip_ids:
        trip = conn.execute("SELECT * FROM trips WHERE id = ? AND ended_at IS NOT NULL", (trip_id,)).fetchone()
        if trip:
            conn.execute("UPDATE trips SET distance_km = ? WHERE id = ?",
                         (trip_summary(conn, trip)["distance_km"], trip_id))


def trip_summary(conn, trip):
    return summarize(locations_for(conn, trip["device"], parse_iso(trip["started_at"]) - timedelta(days=1),
                                   now_local() + timedelta(days=1), trip_id=trip["id"]))


def locations_for(conn, device, start, end, trip_id=None):
    sql = "SELECT * FROM locations WHERE device = ? AND recorded_at >= ? AND recorded_at < ?"
    args = [device, iso(start), iso(end)]
    if trip_id is not None:
        sql += " AND trip_id = ?"
        args.append(trip_id)
    rows = conn.execute(sql + " ORDER BY recorded_at, id", args).fetchall()
    return [{**dict(r), "t": parse_iso(r["recorded_at"])} for r in rows]


def day_bounds(day):
    start = datetime.combine(day, datetime.min.time())
    return start, start + timedelta(days=1)


def summary_json(s):
    """Turn datetimes inside a summary into text so it can be sent as JSON."""
    out = dict(s)
    for key in ("start", "end"):
        if out[key]:
            out[key] = {**out[key], "t": iso(out[key]["t"])}
    out["stops"] = [{**st, "start": iso(st["start"]), "end": iso(st["end"])} for st in s["stops"]]
    out["gaps"] = [{**g, "start": iso(g["start"]), "end": iso(g["end"])} for g in s["gaps"]]
    return out


# ---------------------------------------------------------------- login
PUBLIC_ENDPOINTS = {"login", "static", "osmand", "service_worker"}                    # osmand checks its own key
ACCOUNT_ENDPOINTS = {"home", "logout", "change_password"}           # everyone who is logged in
TRACKER_ENDPOINTS = {"track", "trip_start", "trip_end", "trip_status", "post_location", "post_visit"}   # workers
ADMIN_ENDPOINTS = {"staff", "staff_add", "staff_password", "staff_vehicle", "staff_active", "staff_key",
                   "set_rate"}
# everything else is for managers and admins


def allowed(user, endpoint):
    if endpoint in ACCOUNT_ENDPOINTS:
        return True
    if endpoint in TRACKER_ENDPOINTS:
        return user["role"] == "worker"
    if endpoint in ADMIN_ENDPOINTS:
        return user["role"] == "admin"
    return user["role"] in ("manager", "admin")


def session_user():
    if not session.get("uid"):
        return None
    with db() as conn:
        return conn.execute("SELECT * FROM users WHERE id = ? AND active = 1 AND session_version = ?",
                            (session["uid"], session.get("v"))).fetchone()


@app.before_request
def require_login():
    # browsers say where a request comes from: refuse changes sent by another website's page (CSRF)
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.endpoint != "osmand" \
            and request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
        abort(403)
    g.user = None
    if request.endpoint in PUBLIC_ENDPOINTS or request.endpoint is None:
        return None
    g.user = session_user()
    is_api = request.path.startswith("/api/")
    if not g.user:
        return (jsonify({"error": "login required"}), 401) if is_api else redirect(url_for("login", next=request.path))
    if not allowed(g.user, request.endpoint):
        return (jsonify({"error": "not allowed for your account"}), 403) if is_api else redirect(url_for("home"))
    # a tracker page left open from another login on the same phone must not record under this one
    if request.endpoint in TRACKER_ENDPOINTS and request.method == "POST":
        sender = request_data().get("user_id")
        if sender is not None and str(sender) != str(g.user["id"]):
            return jsonify({"error": "another user is logged in on this phone, reload the page"}), 409
    return None


@app.context_processor
def add_user():
    return {"user": g.get("user")}


def start_session(user):
    session.clear()
    session.permanent = True
    session["uid"], session["v"] = user["id"], user["session_version"]


@app.route("/login", methods=["GET", "POST"])
def login():
    error, code = None, 200
    if request.method == "POST":
        try:
            with db() as conn:
                user = accounts.login(conn, request.form.get("username", ""), request.form.get("password", ""))
        except AccountError as e:
            user, error, code = None, str(e), 429
        if user:
            start_session(user)
            nxt = request.args.get("next", "")
            # only paths on this site: "//evil.com" and "/\\evil.com" would leave it
            if nxt.startswith("/") and not nxt.startswith("//") and "\\" not in nxt:
                return redirect(nxt)
            return redirect(url_for("home"))
        error = error or "Wrong username or password. Check capital letters: phone keyboards often add one at the start"
    return render_template("login.html", error=error), code


@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("login"))


@app.route("/password", methods=["GET", "POST"])
def change_password():
    error = done = None
    if request.method == "POST":
        new = request.form.get("new", "")
        try:
            if new != request.form.get("again"):
                raise AccountError("The two new passwords are different")
            accounts.check_new_password(new)
            with db() as conn:
                if not accounts.login(conn, g.user["username"], request.form.get("old", "")):
                    raise AccountError("The current password is wrong")
                accounts.set_password(conn, g.user["id"], new)
                user = conn.execute("SELECT * FROM users WHERE id = ?", (g.user["id"],)).fetchone()
            start_session(user)      # stay logged in here; every other phone and computer is logged out
            done = "Password changed"
        except AccountError as e:
            error = str(e)
    return render_template("password.html", error=error, done=done)


# ---------------------------------------------------------------- staff accounts (admin)
def staff_page(error=None, new_login=None):
    with db() as conn:
        users = conn.execute("SELECT * FROM users ORDER BY active DESC, role, name").fetchall()
        known = [r["device"] for r in conn.execute(
            "SELECT device FROM trips UNION SELECT device FROM locations ORDER BY device")]
    taken = {u["device"] for u in users if u["active"]}
    return render_template("staff.html", page="staff", users=users, free=[d for d in known if d not in taken],
                           error=error, new_login=new_login), 400 if error else 200


def get_user(conn, user_id):
    return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone() or abort(404)


def vehicle_name(text):
    return clean_device(text) if (text or "").strip() else None


@app.get("/staff")
def staff():
    return staff_page()


@app.post("/staff")
def staff_add():
    f = request.form
    try:
        with db() as conn:
            _, password = accounts.add_user(conn, f.get("username", ""), f.get("name", ""), f.get("role", ""),
                                            vehicle_name(f.get("device")))
    except AccountError as e:
        return staff_page(error=str(e))
    return staff_page(new_login={"username": f["username"].strip(), "password": password})


@app.post("/staff/<int:user_id>/password")
def staff_password(user_id):
    if user_id == g.user["id"]:
        return redirect(url_for("change_password"))
    password = accounts.new_password()
    with db() as conn:
        user = get_user(conn, user_id)
        accounts.set_password(conn, user_id, password)
    return staff_page(new_login={"username": user["username"], "password": password})


@app.post("/staff/<int:user_id>/vehicle")
def staff_vehicle(user_id):
    device = vehicle_name(request.form.get("device"))
    try:
        with db() as conn:
            user = get_user(conn, user_id)
            if user["role"] != "worker" or not device:
                raise AccountError("A worker needs a vehicle / tracking name")
            if open_trip(conn, user["device"]):
                raise AccountError(f"{user['name']} is on duty. Change the vehicle after End day")
            if user["active"]:
                accounts.check_device_free(conn, device, user_id)
            conn.execute("UPDATE users SET device = ? WHERE id = ?", (device, user_id))
    except AccountError as e:
        return staff_page(error=str(e))
    return redirect(url_for("staff"))


@app.post("/staff/<int:user_id>/active")
def staff_active(user_id):
    """Switch an account off (its history stays) or on again."""
    try:
        with db() as conn:
            user = get_user(conn, user_id)
            if user_id == g.user["id"]:
                raise AccountError("You can't switch off your own account")
            if user["active"]:
                trip = open_trip(conn, user["device"]) if user["device"] else None
                if trip:
                    close_trip(conn, trip)
            elif user["device"]:
                accounts.check_device_free(conn, user["device"], user_id)
            conn.execute("UPDATE users SET active = 1 - active, session_version = session_version + 1 WHERE id = ?",
                         (user_id,))
    except AccountError as e:
        return staff_page(error=str(e))
    return redirect(url_for("staff"))


@app.post("/staff/<int:user_id>/key")
def staff_key(user_id):
    """New Traccar key: the old one stops working at once (use it when a phone is lost)."""
    with db() as conn:
        if get_user(conn, user_id)["role"] == "worker":
            conn.execute("UPDATE users SET traccar_key = ? WHERE id = ?", (secrets.token_hex(16), user_id))
    return redirect(url_for("staff"))


# ---------------------------------------------------------------- pages
@app.route("/")
def home():
    return redirect(url_for("track" if g.user["role"] == "worker" else "dashboard"))


@app.route("/live")
def live():
    return render_template("live.html", page="live")


@app.route("/report")
def report():
    return render_template("report.html", page="report")


@app.route("/photos")
def photos():
    return render_template("photos.html", page="photos")


@app.route("/track")
def track():
    return render_template("track.html")


@app.route("/sw.js")
def service_worker():
    """Lets /track open without internet. It must be served from the top folder to be allowed to do that."""
    return send_from_directory(app.static_folder, "sw.js", max_age=0)


@app.route("/uploads/<path:name>")
def uploaded_file(name):
    return send_from_directory(UPLOAD_DIR, name)


# ---------------------------------------------------------------- tracker API (phone)
# The vehicle always comes from the login, never from the phone, so nobody can record as someone else.
def phone_action(handler):
    """Start day, visit and End day can reach the server late (saved on a phone without internet) or twice
    (the answer got lost, so the phone tried again). The phone therefore sends
        event_id   a random id: the same id is only recorded once, a repeat gets the first answer again
        age_ms     how long ago the button was tapped. An age works even if the phone's clock is wrong."""
    @wraps(handler)
    def run():
        data = request_data()
        age = timedelta(milliseconds=min(max(num(data.get("age_ms")) or 0, 0), 1e12))
        if age > MAX_AGE:
            return jsonify({"error": "this was recorded more than 7 days ago, too late to save"}), 400
        now = now_local()
        at = now - timedelta(seconds=int(age.total_seconds()))
        event = f"{g.user['id']}:{str(data['event_id'])[:64]}" if data.get("event_id") else None
        with db() as conn:
            if event:
                conn.execute("DELETE FROM sent_events WHERE at < ?", (iso(now - 2 * MAX_AGE),))
                try:
                    conn.execute("INSERT INTO sent_events (id, at) VALUES (?, ?)", (event, iso(now)))
                except sqlite3.IntegrityError:
                    return jsonify(json.loads(conn.execute("SELECT response FROM sent_events WHERE id = ?",
                                                           (event,)).fetchone()[0]))
            body, status = handler(conn, data, at)
            if status >= 400:
                conn.rollback()        # nothing recorded, so the phone may try again with the same id
            elif event:
                conn.execute("UPDATE sent_events SET response = ? WHERE id = ?", (json.dumps(body), event))
        return jsonify(body), status
    return run


@app.post("/api/trip/start")
@phone_action
def trip_start(conn, data, at):
    device = g.user["device"]
    trip = open_trip(conn, device)
    if trip:  # already running (e.g. the page was reloaded) -> just carry on
        return {"trip_id": trip["id"], "started_at": trip["started_at"], "resumed": True}, 200
    photo, pos = save_proof_photo(conn, device, "start", "Start of day", data, at)
    if not pos:
        return {"error": "location is needed to start the day"}, 400
    trip_id = conn.execute(
        "INSERT INTO trips (device, started_at, start_lat, start_lon, start_photo, user_id) VALUES (?, ?, ?, ?, ?, ?)",
        (device, iso(at), pos[0], pos[1], photo, g.user["id"])).lastrowid
    attach_stray_points(conn, device)          # GPS points that arrived before a late Start day
    return {"trip_id": trip_id, "started_at": iso(at), "resumed": False}, 201


def close_trip(conn, trip, photo=None, pos=None, at=None):
    s = trip_summary(conn, trip)
    end = s["end"] or {}
    lat, lon = pos if pos else (end.get("lat"), end.get("lon"))
    conn.execute("UPDATE trips SET ended_at = ?, end_lat = ?, end_lon = ?, distance_km = ?, end_photo = ? "
                 "WHERE id = ?", (max(iso(at or now_local()), trip["started_at"]), lat, lon, s["distance_km"], photo, trip["id"]))
    return s


@app.post("/api/trip/end")
@phone_action
def trip_end(conn, data, at):
    device = g.user["device"]
    trip = open_trip(conn, device)
    if not trip or parse_iso(trip["started_at"]) > at + TRIP_GRACE:
        return {"error": "no trip is running for this device"}, 404
    photo, pos = save_proof_photo(conn, device, "end", "End of day", data, at)
    s = close_trip(conn, trip, photo, pos, at)
    return {"trip_id": trip["id"], "distance_km": s["distance_km"], "duration_s": s["duration_s"]}, 200


@app.get("/api/trip/status")
def trip_status():
    device = g.user["device"]
    with db() as conn:
        trip = open_trip(conn, device)
        start, end = day_bounds(now_local().date())
        s = summarize(locations_for(conn, device, start, end))
    return jsonify({
        "device": device,
        "trip": dict(trip) if trip else None,
        "today_km": s["distance_km"],
        "today_points": s["points_used"],
    })


def save_location(conn, user, p):
    """Store one GPS point in the trip that was running when it was recorded.
    Returns (saved, trip_id)."""
    lat, lon = num(p.get("lat")), num(p.get("lon"))
    if not valid_latlon(lat, lon):
        return False, None
    t = time_from_client(p.get("ts"))
    trip = trip_at(conn, user["device"], t)
    trip_id = trip["id"] if trip else None
    conn.execute(
        "INSERT INTO locations (device, trip_id, lat, lon, accuracy, speed, heading, altitude, battery, "
        "recorded_at, received_at, user_id, shake, turn_a, turn_b) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (user["device"], trip_id, lat, lon, num(p.get("accuracy")), num(p.get("speed")), num(p.get("heading")),
         num(p.get("altitude")), num(p.get("battery")), iso(t), iso(now_local()), user["id"],
         num(p.get("shake")), num(p.get("turn_a")), num(p.get("turn_b"))))
    return True, trip_id


@app.post("/api/location")
def post_location():
    """Body: {points: [{lat, lon, accuracy, speed, heading, altitude, battery, ts}, ...]}.
    Many points at once is allowed, so a phone that was offline can send everything it saved."""
    data = request_data()
    points = data.get("points") or [data]
    if not isinstance(points, list) or len(points) > 1000:
        return jsonify({"error": "points must be a list of at most 1000"}), 400
    with db() as conn:
        results = [save_location(conn, g.user, p) for p in points if isinstance(p, dict)]
        refresh_closed_trips(conn, {trip_id for _, trip_id in results if trip_id})
        trip = open_trip(conn, g.user["device"])
    return jsonify({"saved": sum(ok for ok, _ in results), "trip_id": trip["id"] if trip else None})


@app.post("/api/visit")
@phone_action
def post_visit(conn, data, at):
    """A marketing visit (shop, client, dealer) at the current position, with a note and optional photo."""
    photo, pos = save_proof_photo(conn, g.user["device"], "visit", "Visit", data, at)
    if not pos:
        return {"error": "lat and lon are required"}, 400
    return {"photo": photo, "lat": pos[0], "lon": pos[1]}, 201


@app.route("/osmand", methods=["GET", "POST"])
def osmand():
    """For the free 'Traccar Client' phone app (OsmAnd protocol), which keeps tracking with the
    screen off. Its server URL is  https://<your-site>/osmand?key=<the worker's own key>  (Staff page).
    The key decides whose vehicle it is; the device id typed in the app is ignored."""
    args = request.values
    with db() as conn:
        user = conn.execute("SELECT * FROM users WHERE traccar_key = ? AND active = 1 AND role = 'worker'",
                            (args.get("key", ""),)).fetchone()
    if not user:
        return "bad key", 403
    device = user["device"]
    ts = num(args.get("timestamp"))
    if ts is not None and ts < 10_000_000_000:  # seconds -> milliseconds
        ts *= 1000
    speed_knots = num(args.get("speed"))
    p = {"lat": args.get("lat"), "lon": args.get("lon"), "accuracy": args.get("accuracy"),
         "speed": speed_knots * 0.514444 if speed_knots is not None else None,   # knots -> m/s
         "heading": args.get("bearing"), "altitude": args.get("altitude"), "battery": args.get("batt"),
         "ts": ts}
    if not valid_latlon(num(p["lat"]), num(p["lon"])):
        return "bad lat/lon", 400
    with db() as conn:
        t = time_from_client(ts)
        # the app has no Start/End buttons, so a point outside every trip starts a new one
        if not trip_at(conn, device, t) and not open_trip(conn, device):
            conn.execute("INSERT INTO trips (device, started_at, start_lat, start_lon, user_id) VALUES (?, ?, ?, ?, ?)",
                         (device, iso(t), num(p["lat"]), num(p["lon"]), user["id"]))
        _, trip_id = save_location(conn, user, p)
        refresh_closed_trips(conn, {trip_id} - {None})
    return "OK"


# ---------------------------------------------------------------- manager API
@app.get("/api/devices")
def devices():
    with db() as conn:
        rows = conn.execute("SELECT device FROM locations UNION SELECT device FROM trips "
                            "UNION SELECT device FROM points ORDER BY device").fetchall()
    return jsonify([r["device"] for r in rows])


# ---------------------------------------------------------------- calculated days (cached)
def cached(conn, kind, device, day, signature, calculate):
    """Reuse a day's result until its data changes. The signature describes that data."""
    row = conn.execute("SELECT signature, result FROM day_cache WHERE kind = ? AND device = ? AND day = ?",
                       (kind, device, day.isoformat())).fetchone()
    if row and row["signature"] == signature:
        return json.loads(row["result"])
    result = calculate()
    conn.execute("INSERT OR REPLACE INTO day_cache VALUES (?, ?, ?, ?, ?)",
                 (kind, device, day.isoformat(), signature, json.dumps(result)))
    return result


def day_signature(conn, table, device, day):
    start, end = day_bounds(day)
    n, last = conn.execute(f"SELECT COUNT(*), MAX(id) FROM {table} WHERE device = ? AND recorded_at >= ? AND recorded_at < ?",
                           (device, iso(start), iso(end))).fetchone()
    return f"{n}:{last}"


def day_summary(conn, device, day):
    return cached(conn, "summary", device, day, "1/" + day_signature(conn, "locations", device, day),
                  lambda: summary_json(summarize(locations_for(conn, device, *day_bounds(day)))))


def day_trust(conn, device, day):
    """The trust interval of trust.py for one vehicle and day."""
    start, end = day_bounds(day)
    now = now_local()
    trips = [(parse_iso(t["started_at"]), min(parse_iso(t["ended_at"]) or now, end)) for t in conn.execute(
        "SELECT started_at, ended_at FROM trips WHERE device = ? AND started_at >= ? AND started_at < ?",
        (device, iso(start), iso(end)))]
    running = any(e == now for _, e in trips)
    signature = "/".join(["2", day_signature(conn, "locations", device, day), day_signature(conn, "points", device, day),
                          str([iso(e) for _, e in trips if e != now]), now.strftime("%H:%M")[:-1] if running else ""])

    def calculate():
        proof = [{**dict(v), "t": parse_iso(v["recorded_at"])} for v in conn.execute(
            "SELECT lat, lon, exif_gap_m, recorded_at FROM points WHERE device = ? AND recorded_at >= ? "
            "AND recorded_at < ? AND source IN ('start', 'visit', 'end')", (device, iso(start), iso(end)))]
        history = {trust.cell(p) for p in conn.execute(
            "SELECT lat, lon FROM locations WHERE device = ? AND recorded_at >= ? AND recorded_at < ?",
            (device, iso(start - timedelta(days=14)), iso(start)))}
        return trust.assess(locations_for(conn, device, start, end), proof, history, trips)
    return cached(conn, "trust", device, day, signature, calculate)


def day_clients(conn, device, day):
    """Automatic arrive / leave times at the clients' circles."""
    clients = [dict(c) for c in conn.execute("SELECT * FROM clients ORDER BY name")]
    if not clients:
        return []
    signature = json.dumps([[c["name"], c["lat"], c["lon"], c["radius_m"]] for c in clients])

    def calculate():
        pts, _ = clean(locations_for(conn, device, *day_bounds(day)))
        found = [v for c in clients for v in geofence_visits(pts, c)]
        return [{**v, "arrive": iso(v["arrive"]), "leave": iso(v["leave"])} for v in sorted(found, key=lambda v: v["arrive"])]
    return cached(conn, "clients", device, day, day_signature(conn, "locations", device, day) + signature, calculate)


@app.get("/api/live")
def live_status():
    now = now_local()
    return jsonify({"now": iso(now), "vehicles": live_vehicles(now)})


def live_vehicles(now):
    """Latest position and today's numbers for every vehicle."""
    out = []
    with db() as conn:
        names = [r["device"] for r in conn.execute("SELECT DISTINCT device FROM locations")]
        for device in names:
            last2 = conn.execute("SELECT * FROM locations WHERE device = ? ORDER BY recorded_at DESC, id DESC "
                                 "LIMIT 2", (device,)).fetchall()
            last = dict(last2[0])
            seen = parse_iso(last["recorded_at"])
            online = now - seen <= ONLINE_WINDOW
            speed = last["speed"]
            if speed is None and len(last2) == 2:
                dt = (seen - parse_iso(last2[1]["recorded_at"])).total_seconds()
                if dt > 0:
                    speed = haversine_m(last2[1]["lat"], last2[1]["lon"], last["lat"], last["lon"]) / dt
            moving = (speed or 0) > 1.5   # m/s, about 5 km/h
            trip = open_trip(conn, device)
            today = day_summary(conn, device, now.date())
            out.append({
                "device": device,
                "lat": last["lat"], "lon": last["lon"],
                "accuracy": last["accuracy"], "battery": last["battery"], "heading": last["heading"],
                "speed_kmh": round((speed or 0) * 3.6, 1),
                "last_seen": last["recorded_at"],
                "seconds_ago": int((now - seen).total_seconds()),
                "status": "offline" if not online else "moving" if moving else "stopped",
                "on_duty": trip is not None,
                "trip_started_at": trip["started_at"] if trip else None,
                "today_km": today["distance_km"],
                "today_route": today["route"],
            })
    return out


def build_report(device, day):
    start, end = day_bounds(day)
    with db() as conn:
        s = day_summary(conn, device, day)
        believed, clients = day_trust(conn, device, day), day_clients(conn, device, day)
        trips = [dict(r) for r in conn.execute(
            "SELECT t.*, u.name AS recorded_by FROM trips t LEFT JOIN users u ON u.id = t.user_id "
            "WHERE t.device = ? AND started_at >= ? AND started_at < ? ORDER BY started_at",
            (device, iso(start), iso(end)))]
        visits = [dict(r) for r in conn.execute(
            "SELECT * FROM points WHERE device = ? AND recorded_at >= ? AND recorded_at < ? ORDER BY recorded_at",
            (device, iso(start), iso(end)))]
    return {"device": device, "date": day.isoformat(), "summary": s, "trips": trips,
            "visits": visits, "trust": believed, "client_visits": clients}


def report_args():
    device = clean_device(request.args.get("device"))
    try:
        day = date.fromisoformat(request.args.get("date") or now_local().date().isoformat())
    except ValueError:
        abort(400)
    return device, day


@app.get("/api/report")
def report_json():
    return jsonify(build_report(*report_args()))


def recorded_by(rep):
    return sorted({t["recorded_by"] or "before accounts" for t in rep["trips"]})


def csv_text(text):
    """Excel runs cells that start with = + - @ as formulas; a quote in front makes them plain text."""
    text = str(text or "")
    return "'" + text if text[:1] in "=+-@\t\r" else text


def hms(seconds):
    seconds = int(seconds or 0)
    return f"{seconds // 3600}h {seconds % 3600 // 60:02d}m"


@app.get("/api/report.csv")
def report_csv():
    rep = build_report(*report_args())
    s = rep["summary"]
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Daily travel report"])
    w.writerow(["Vehicle", csv_text(rep["device"])])
    w.writerow(["Recorded by", ", ".join(recorded_by(rep))])
    w.writerow(["Date", rep["date"]])
    w.writerow(["Start time", s["start"]["t"] if s["start"] else ""])
    w.writerow(["Start lat,lon", f'{s["start"]["lat"]:.6f},{s["start"]["lon"]:.6f}' if s["start"] else ""])
    w.writerow(["End time", s["end"]["t"] if s["end"] else ""])
    w.writerow(["End lat,lon", f'{s["end"]["lat"]:.6f},{s["end"]["lon"]:.6f}' if s["end"] else ""])
    w.writerow(["Distance (km)", s["distance_km"]])
    w.writerow(["Total time", hms(s["duration_s"])])
    w.writerow(["Moving time", hms(s["moving_s"])])
    w.writerow(["Stopped time", hms(s["stopped_s"])])
    w.writerow(["Average moving speed (km/h)", s["avg_kmh"]])
    w.writerow(["Top speed (km/h)", s["max_kmh"]])
    w.writerow(["Tracking gaps (phone sent nothing)", len(s["gaps"])])
    t = rep["trust"]
    w.writerow(["Trust", f'{t["verdict"]} ({t["low"]:.0%} to {t["high"]:.0%})'])
    w.writerow([])
    w.writerow(["Client visits (from GPS)"])
    w.writerow(["Client", "Arrive", "Leave", "Duration"])
    for v in rep["client_visits"]:
        w.writerow([csv_text(v["client"]), v["arrive"], v["leave"], hms(v["duration_s"])])
    w.writerow([])
    w.writerow(["Stops"])
    w.writerow(["#", "From", "To", "Duration", "Lat", "Lon", "Map link"])
    for i, st in enumerate(s["stops"], 1):
        w.writerow([i, st["start"], st["end"], hms(st["duration_s"]), f'{st["lat"]:.6f}', f'{st["lon"]:.6f}',
                    f'https://www.google.com/maps?q={st["lat"]:.6f},{st["lon"]:.6f}'])
    w.writerow([])
    w.writerow(["Tracking gaps"])
    w.writerow(["From", "To", "Length", "Moved (km)"])
    for g in s["gaps"]:
        w.writerow([g["start"], g["end"], hms(g["duration_s"]), g["jump_km"]])
    w.writerow([])
    w.writerow(["Visits / photos"])
    w.writerow(["Time", "Type", "Note", "Lat", "Lon", "Reached server"])
    for v in rep["visits"]:
        w.writerow([v["recorded_at"], v["source"], csv_text(v["label"]), f'{v["lat"]:.6f}', f'{v["lon"]:.6f}',
                    v["received_at"] or ""])
    name = f'report_{secure_filename(rep["device"]) or "vehicle"}_{rep["date"]}.csv'
    return Response("﻿" + buf.getvalue(), mimetype="text/csv",   # ﻿ so Excel reads it as UTF-8
                    headers={"Content-Disposition": f"attachment; filename={name}"})


@app.get("/api/report.gpx")
def report_gpx():
    """The day's route as GPX, which opens in Google Earth, Strava, OsmAnd, QGIS..."""
    device, day = report_args()
    start, end = day_bounds(day)
    with db() as conn:
        pts = locations_for(conn, device, start, end)
    from xml.sax.saxutils import escape
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<gpx version="1.1" creator="Geotag Tracking System" xmlns="http://www.topografix.com/GPX/1/1">',
             f"<trk><name>{escape(device)} {day.isoformat()}</name><trkseg>"]
    for p in pts:
        utc = p["t"].replace(tzinfo=TZ).astimezone(ZoneInfo("UTC")).strftime("%Y-%m-%dT%H:%M:%SZ")
        lines.append(f'<trkpt lat="{p["lat"]:.7f}" lon="{p["lon"]:.7f}"><time>{utc}</time></trkpt>')
    lines.append("</trkseg></trk></gpx>")
    name = f'route_{secure_filename(device) or "vehicle"}_{day.isoformat()}.gpx'
    return Response("\n".join(lines), mimetype="application/gpx+xml",
                    headers={"Content-Disposition": f"attachment; filename={name}"})


# ---------------------------------------------------------------- dashboard, clients, monthly report
@app.route("/dashboard")
def dashboard():
    return render_template("dashboard.html", page="dashboard")


@app.get("/api/dashboard")
def dashboard_json():
    now = now_local()
    today = now.date()
    start, end = day_bounds(today)
    vehicles = live_vehicles(now)
    with db() as conn:
        events = [{"id": f"p{e['id']}", "t": e["recorded_at"], "kind": e["source"], "device": e["device"], "text": e["label"]}
                  for e in conn.execute("SELECT * FROM points WHERE recorded_at >= ? AND recorded_at < ? "
                                        "AND source IN ('start', 'visit', 'end')", (iso(start), iso(end)))]
        visits, reached = sum(e["kind"] == "visit" for e in events), set()
        for v in vehicles:
            v.pop("today_route")
            v["trust"] = None
            if conn.execute("SELECT 1 FROM trips WHERE device = ? AND started_at >= ?", (v["device"], iso(start))).fetchone():
                v["trust"] = day_trust(conn, v["device"], today)
            for c in day_clients(conn, v["device"], today):
                reached.add(c["client"])
                events.append({"id": f"c{v['device']}{c['client']}{c['arrive']}", "t": c["arrive"], "kind": "client",
                               "device": v["device"], "text": f"Arrived at {c['client']}"})
        days = []
        for back in range(13, -1, -1):
            day = today - timedelta(days=back)
            km = sum(day_summary(conn, v["device"], day)["distance_km"] for v in vehicles)
            days.append({"day": day.isoformat(), "km": round(km, 2)})
        clients = conn.execute("SELECT COUNT(*) FROM clients").fetchone()[0]
    return jsonify({"now": iso(now), "vehicles": vehicles, "days": days, "visits": visits,
                    "clients": clients, "clients_reached": len(reached),
                    "events": sorted(events, key=lambda e: e["t"], reverse=True)[:20]})


@app.route("/clients")
def clients_page():
    return render_template("clients.html", page="clients")


@app.get("/api/clients")
def list_clients():
    """Every client with its last automatic visit in the past 30 days."""
    with db() as conn:
        rows = {c["name"]: {**dict(c), "last": None} for c in conn.execute("SELECT * FROM clients ORDER BY name")}
        today = now_local().date()
        since = iso(day_bounds(today - timedelta(days=30))[0])
        for d in conn.execute("SELECT DISTINCT device, substr(recorded_at, 1, 10) AS day FROM locations "
                              "WHERE recorded_at >= ?", (since,)).fetchall() if rows else []:
            for v in day_clients(conn, d["device"], date.fromisoformat(d["day"])):
                c = rows[v["client"]]
                if not c["last"] or v["arrive"] > c["last"]["arrive"]:
                    c["last"] = {**v, "device": d["device"]}
    return jsonify(list(rows.values()))


@app.post("/api/clients")
def add_client():
    data = request_data()
    name = " ".join(str(data.get("name") or "").split())[:60]
    lat, lon, radius = num(data.get("lat")), num(data.get("lon")), num(data.get("radius_m") or 150)
    if not name or not valid_latlon(lat, lon) or not radius or not 30 <= radius <= 2000:
        return jsonify({"error": "a name, a place on the map and a radius of 30 to 2000 m are needed"}), 400
    try:
        with db() as conn:
            cur = conn.execute("INSERT INTO clients (name, lat, lon, radius_m) VALUES (?, ?, ?, ?)", (name, lat, lon, radius))
    except sqlite3.IntegrityError:
        return jsonify({"error": "a client with this name already exists"}), 409
    return jsonify({"id": cur.lastrowid}), 201


@app.delete("/api/clients/<int:client_id>")
def delete_client(client_id):
    with db() as conn:
        if not conn.execute("DELETE FROM clients WHERE id = ?", (client_id,)).rowcount:
            abort(404)
    return "", 204


@app.route("/monthly")
def monthly():
    return render_template("monthly.html", page="monthly", month=now_local().strftime("%Y-%m"))


def build_month(month):
    """Km and fuel money per vehicle, split by how far each day can be trusted."""
    try:
        first = date.fromisoformat(month + "-01")
    except ValueError:
        abort(400)
    start, end = day_bounds(first)[0], day_bounds((first + timedelta(days=32)).replace(day=1))[0]
    out = {}
    with db() as conn:
        rates = {r["device"]: r["rate"] for r in conn.execute("SELECT * FROM fuel_rates")}
        for r in conn.execute("SELECT DISTINCT device, substr(recorded_at, 1, 10) AS day FROM locations "
                              "WHERE recorded_at >= ? AND recorded_at < ? ORDER BY device, day", (iso(start), iso(end))).fetchall():
            day = date.fromisoformat(r["day"])
            km = day_summary(conn, r["device"], day)["distance_km"]
            v = out.setdefault(r["device"], {"device": r["device"], "days": 0, "km": 0.0, "verified": 0.0, "unclear": 0.0,
                                             "suspicious": 0.0, "client_visits": 0, "rate": rates.get(r["device"])})
            v["days"] += 1
            v["km"] += km
            v[day_trust(conn, r["device"], day)["verdict"]] += km
            v["client_visits"] += len(day_clients(conn, r["device"], day))
    for v in out.values():
        for key in ("km", "verified", "unclear", "suspicious"):
            v[key] = round(v[key], 2)
        v["amount"] = round(v["km"] * v["rate"], 2) if v["rate"] else None
    return list(out.values())


@app.get("/api/monthly")
def monthly_json():
    return jsonify(build_month(request.args.get("month", "")))


@app.get("/api/monthly.csv")
def monthly_csv():
    month = request.args.get("month", "")
    rows = build_month(month)
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Vehicle", "Days", "Km", "Km verified", "Km unclear", "Km suspicious", "Client visits", "Rate per km", "Amount"])
    for v in rows:
        w.writerow([csv_text(v["device"])] + [v[k] for k in ("days", "km", "verified", "unclear", "suspicious",
                                                            "client_visits", "rate", "amount")])
    return Response("\ufeff" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename=monthly_{month}.csv"})


@app.post("/api/rate")
def set_rate():
    data = request_data()
    rate = num(data.get("rate"))
    if rate is None or not 0 <= rate <= 1000:
        return jsonify({"error": "the rate must be between 0 and 1000 per km"}), 400
    with db() as conn:
        conn.execute("INSERT OR REPLACE INTO fuel_rates VALUES (?, ?)", (clean_device(data.get("device")), rate))
    return "", 204


# ---------------------------------------------------------------- photo geotag API
@app.get("/api/points")
def list_points():
    sql, args = "SELECT * FROM points WHERE source IN ('photo', 'checkin')", []
    device = request.args.get("device")
    if device:
        sql += " AND device = ?"
        args.append(device)
    sql += " ORDER BY recorded_at, id"
    with db() as conn:
        rows = [dict(r) for r in conn.execute(sql, args)]
    return jsonify(rows)


@app.post("/api/upload")
def upload_photos():
    device = clean_device(request.form.get("device"))
    saved, skipped = [], []
    for f in request.files.getlist("photos"):
        original = secure_filename(f.filename or "") or "photo.jpg"
        ext = os.path.splitext(original)[1].lower()
        if ext not in ALLOWED_EXT:
            skipped.append({"file": original, "reason": "not an image type we read"})
            continue
        stored = f"{uuid.uuid4().hex[:10]}_{original}"
        path = os.path.join(UPLOAD_DIR, stored)
        f.save(path)
        try:
            tag = read_geotag(path)
        except Exception:  # unreadable / corrupt image
            tag = None
        if not tag:
            os.remove(path)
            skipped.append({"file": original, "reason": "no GPS geotag in this photo"})
            continue
        with db() as conn:
            cur = conn.execute(
                "INSERT INTO points (source, device, label, lat, lon, altitude, filename, recorded_at, user_id) "
                "VALUES ('photo', ?, ?, ?, ?, ?, ?, ?, ?)",
                (device, original, tag["lat"], tag["lon"], tag["altitude"], stored,
                 tag["taken_at"] or iso(now_local()), g.user["id"]),
            )
            saved.append({"id": cur.lastrowid, "file": original, **tag})
    return jsonify({"saved": saved, "skipped": skipped})


@app.post("/api/checkin")
def checkin():
    data = request.get_json(silent=True) or {}
    lat, lon = num(data.get("lat")), num(data.get("lon"))
    if not valid_latlon(lat, lon):
        return jsonify({"error": "lat and lon are required numbers in range"}), 400
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO points (source, device, label, lat, lon, accuracy, recorded_at, user_id) "
            "VALUES ('checkin', ?, ?, ?, ?, ?, ?, ?)",
            (clean_device(data.get("device")), (data.get("label") or "Check-in")[:80], lat, lon,
             num(data.get("accuracy")), iso(now_local()), g.user["id"]),
        )
    return jsonify({"id": cur.lastrowid}), 201


@app.delete("/api/points/<int:point_id>")
def delete_point(point_id):
    with db() as conn:
        row = conn.execute("SELECT filename FROM points WHERE id = ?", (point_id,)).fetchone()
        if not row:
            abort(404)
        conn.execute("DELETE FROM points WHERE id = ?", (point_id,))
    if row["filename"]:
        try:
            os.remove(os.path.join(UPLOAD_DIR, row["filename"]))
        except FileNotFoundError:
            pass
    return "", 204


@app.get("/api/stats")
def stats():
    """Photo/check-in pins per device, with the distance along them in time order."""
    with db() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM points WHERE source IN ('photo', 'checkin') "
                                              "ORDER BY recorded_at, id")]
    devices_ = {}
    for p in rows:
        d = devices_.setdefault(p["device"], {"device": p["device"], "points": 0, "distance_km": 0.0, "_last": None})
        if d["_last"]:
            d["distance_km"] += haversine_m(d["_last"]["lat"], d["_last"]["lon"], p["lat"], p["lon"]) / 1000
        d["_last"] = p
        d["points"] += 1
    out = []
    for d in devices_.values():
        d.pop("_last")
        d["distance_km"] = round(d["distance_km"], 3)
        out.append(d)
    return jsonify(out)


@app.get("/api/export.geojson")
def export_geojson():
    with db() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM points ORDER BY recorded_at, id")]
    features = [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [r["lon"], r["lat"]]},
            "properties": {k: r[k] for k in ("id", "source", "device", "label", "altitude", "recorded_at")},
        }
        for r in rows
    ]
    resp = jsonify({"type": "FeatureCollection", "features": features})
    resp.headers["Content-Disposition"] = "attachment; filename=geotags.geojson"
    return resp


init_db()


@app.cli.command("reset-password")
@click.argument("username")
def reset_password(username):
    """Forgot the admin password? Run:  flask reset-password admin"""
    password = accounts.new_password()
    with db() as conn:
        user = conn.execute("SELECT id FROM users WHERE username = ?", (username,)).fetchone()
        if not user:
            raise click.ClickException("no such user")
        accounts.set_password(conn, user["id"], password)
    click.echo(f"New password for {username}: {password}")


if __name__ == "__main__":
    with db() as _conn:
        if accounts.uses_default_password(_conn):
            print(" * WARNING: 'admin' still has the default password. Change it before sharing the app.")
    # host=0.0.0.0 lets a phone on the same Wi-Fi open it (location needs HTTPS though - see README)
    # debug mode only when asked for: its error pages must never be reachable from the internet
    app.run(host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 5000)),
            debug=os.environ.get("FLASK_DEBUG") == "1")
