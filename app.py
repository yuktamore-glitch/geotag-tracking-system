"""Geotag Tracking System - a Flask web app.

* Upload photos -> the GPS location hidden in each photo (EXIF geotag) is read and pinned on a map.
* Live check-in -> your browser's current location is saved for a device / person.
* Every device gets a track: its points joined in time order, with total distance.
"""

import math
import os
import sqlite3
import uuid
from datetime import datetime

from flask import Flask, abort, jsonify, render_template, request, send_from_directory
from werkzeug.utils import secure_filename

from geotag import read_geotag

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
UPLOAD_DIR = os.path.join(BASE_DIR, "uploads")
DB_PATH = os.path.join(BASE_DIR, "geotag.db")
ALLOWED_EXT = {".jpg", ".jpeg", ".tif", ".tiff", ".png", ".webp", ".heic"}

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 50 * 1024 * 1024  # 50 MB per request


# ---------------------------------------------------------------- database
def db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    os.makedirs(UPLOAD_DIR, exist_ok=True)
    with db() as conn:
        conn.execute(
            """CREATE TABLE IF NOT EXISTS points (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                source     TEXT NOT NULL,          -- 'photo' or 'checkin'
                device     TEXT NOT NULL,          -- who / what is being tracked
                label      TEXT,
                lat        REAL NOT NULL,
                lon        REAL NOT NULL,
                altitude   REAL,
                accuracy   REAL,
                filename   TEXT,
                recorded_at TEXT NOT NULL          -- when the point happened
            )"""
        )


def now_iso():
    return datetime.now().replace(microsecond=0).isoformat()


def clean_device(name):
    name = (name or "").strip()[:40]
    return name or "default"


def haversine_km(a, b):
    """Distance in km between two points on Earth."""
    r = 6371.0
    lat1, lon1, lat2, lon2 = map(math.radians, (a["lat"], a["lon"], b["lat"], b["lon"]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


# ---------------------------------------------------------------- pages
@app.route("/")
def index():
    return render_template("index.html")


@app.route("/uploads/<path:name>")
def uploaded_file(name):
    return send_from_directory(UPLOAD_DIR, name)


# ---------------------------------------------------------------- API
@app.get("/api/points")
def list_points():
    sql, args = "SELECT * FROM points", []
    device = request.args.get("device")
    if device:
        sql += " WHERE device = ?"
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
                "INSERT INTO points (source, device, label, lat, lon, altitude, filename, recorded_at) "
                "VALUES ('photo', ?, ?, ?, ?, ?, ?, ?)",
                (device, original, tag["lat"], tag["lon"], tag["altitude"], stored, tag["taken_at"] or now_iso()),
            )
            saved.append({"id": cur.lastrowid, "file": original, **tag})
    return jsonify({"saved": saved, "skipped": skipped})


@app.post("/api/checkin")
def checkin():
    data = request.get_json(silent=True) or {}
    try:
        lat, lon = float(data["lat"]), float(data["lon"])
    except (KeyError, TypeError, ValueError):
        return jsonify({"error": "lat and lon are required numbers"}), 400
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return jsonify({"error": "lat/lon out of range"}), 400
    accuracy = data.get("accuracy")
    with db() as conn:
        cur = conn.execute(
            "INSERT INTO points (source, device, label, lat, lon, accuracy, recorded_at) "
            "VALUES ('checkin', ?, ?, ?, ?, ?, ?)",
            (clean_device(data.get("device")), (data.get("label") or "Check-in")[:80], lat, lon,
             float(accuracy) if accuracy is not None else None, now_iso()),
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
    """Per device: number of points and total distance travelled along its track."""
    with db() as conn:
        rows = [dict(r) for r in conn.execute("SELECT * FROM points ORDER BY recorded_at, id")]
    devices = {}
    for p in rows:
        d = devices.setdefault(p["device"], {"device": p["device"], "points": 0, "distance_km": 0.0, "_last": None})
        if d["_last"]:
            d["distance_km"] += haversine_km(d["_last"], p)
        d["_last"] = p
        d["points"] += 1
    out = []
    for d in devices.values():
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

if __name__ == "__main__":
    app.run(debug=True)
