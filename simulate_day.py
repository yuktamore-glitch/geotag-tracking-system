"""Fill the database with a realistic DEMO day, so you can see the live map and daily report
without going outside.

  * "MH12 AB 1234 - Rahul": a full finished day around Pune: start photo, 2 dealer visits,
    a 20-minute tracking gap (phone switched off), a GPS glitch, end photo.
  * "MH12 CD 5678 - Priya": on duty right now and still moving.

Run:  python simulate_day.py          (run  python simulate_day.py --clear  to remove the demo data)
"""

import math
import os
import random
import sys
import uuid
from datetime import timedelta

from PIL import Image, ImageDraw

import app
from tracking import haversine_m

random.seed(7)
RAHUL, PRIYA = "MH12 AB 1234 - Rahul", "MH12 CD 5678 - Priya"

# (name, lat, lon, minutes to stay there)
RAHUL_PLAN = [
    ("Office, Shivajinagar", 18.53080, 73.84750, 0),
    ("FC Road", 18.52450, 73.84120, 0),
    ("Deccan Gymkhana", 18.51670, 73.84170, 0),
    ("Karve Road", 18.50750, 73.82950, 0),
    ("Dealer: Kothrud", 18.50740, 73.80770, 40),
    ("Paud Road", 18.50400, 73.81500, 0),
    ("Dealer: Karve Nagar", 18.48900, 73.82000, 30),
    ("Sinhagad Road", 18.48700, 73.83700, 0),
    ("Lunch, Swargate", 18.50180, 73.86360, 45),
    ("Camp", 18.51700, 73.87700, 0),
    ("Office, Shivajinagar", 18.53060, 73.84770, 0),
]
PRIYA_PLAN = [
    ("Hadapsar office", 18.50890, 73.92600, 0),
    ("Magarpatta", 18.51450, 73.93050, 0),
    ("Dealer: Kharadi", 18.55150, 73.93500, 12),
    ("Viman Nagar", 18.56790, 73.91430, 0),
    ("Yerawada", 18.55300, 73.88800, 0),
]


def proof_photo(kind, text, color):
    img = Image.new("RGB", (640, 480), color)
    d = ImageDraw.Draw(img)
    d.rectangle([20, 20, 620, 460], outline="white", width=4)
    d.text((40, 40), f"DEMO {kind.upper()} PHOTO\n\n{text}", fill="white")
    name = f"{kind}_{uuid.uuid4().hex[:10]}.jpg"
    img.save(os.path.join(app.UPLOAD_DIR, name), quality=85)
    return name


def drive(plan, t, speed_kmh=20, every_s=15):
    """Yield GPS points along the plan: driving between places, waiting at stops."""
    for (name, lat1, lon1, wait), (_, lat2, lon2, _w) in zip(plan, plan[1:] + [plan[-1]]):
        for _ in range(int(wait * 60 / every_s)):          # waiting: GPS jitter of a few metres
            t += timedelta(seconds=every_s)
            yield t, lat1 + random.gauss(0, 0.00004), lon1 + random.gauss(0, 0.00004), 0.0, name
        dist = haversine_m(lat1, lon1, lat2, lon2) * 1.25   # roads are ~25% longer than a straight line
        steps = max(1, int(dist / (speed_kmh / 3.6) / every_s))
        for k in range(1, steps + 1):                       # driving
            f = k / steps
            wiggle = math.sin(f * math.pi * 3) * 0.0006     # roads aren't straight
            t += timedelta(seconds=every_s)
            yield (t, lat1 + (lat2 - lat1) * f + wiggle * 0.3 + random.gauss(0, 0.00003),
                   lon1 + (lon2 - lon1) * f + wiggle * 0.2 + random.gauss(0, 0.00003),
                   speed_kmh / 3.6 * random.uniform(0.6, 1.4), None)


def add_point(conn, device, trip_id, t, lat, lon, speed, accuracy=None, battery=80):
    conn.execute(
        "INSERT INTO locations (device, trip_id, lat, lon, accuracy, speed, battery, recorded_at, received_at) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (device, trip_id, lat, lon, accuracy or random.uniform(4, 15), speed, battery, app.iso(t), app.iso(t)))


def add_pin(conn, device, kind, label, t, lat, lon, photo, exif_gap_m=None):
    conn.execute(
        "INSERT INTO points (source, device, label, lat, lon, accuracy, filename, exif_gap_m, recorded_at) "
        "VALUES (?, ?, ?, ?, ?, 8, ?, ?, ?)", (kind, device, label, lat, lon, photo, exif_gap_m, app.iso(t)))


def clear(conn):
    for dev in (RAHUL, PRIYA):
        for (f,) in conn.execute("SELECT filename FROM points WHERE device = ? AND filename IS NOT NULL", (dev,)):
            try:
                os.remove(os.path.join(app.UPLOAD_DIR, f))
            except FileNotFoundError:
                pass
        for table in ("locations", "trips", "points"):
            conn.execute(f"DELETE FROM {table} WHERE device = ?", (dev,))


def rahul_day(conn, start):
    cur = conn.execute("INSERT INTO trips (device, started_at, start_lat, start_lon, start_photo) VALUES (?, ?, ?, ?, ?)",
                       (RAHUL, app.iso(start), RAHUL_PLAN[0][1], RAHUL_PLAN[0][2], None))
    trip_id = cur.lastrowid
    photo = proof_photo("start", "Odometer 45,210 km\nOffice, Shivajinagar", (47, 158, 68))
    conn.execute("UPDATE trips SET start_photo = ? WHERE id = ?", (photo, trip_id))
    add_pin(conn, RAHUL, "start", "Start of day", start, RAHUL_PLAN[0][1], RAHUL_PLAN[0][2], photo)

    pts = list(drive(RAHUL_PLAN, start))
    visited, battery = set(), 92.0
    gap_from = len(pts) - 70                            # phone off for ~12 min on the way back
    gap_to = gap_from + 50
    glitch, indoor = int(len(pts) * 0.25), int(len(pts) * 0.45)
    for i, (t, lat, lon, speed, place) in enumerate(pts):
        battery -= 0.02
        if gap_from <= i < gap_to:
            continue
        if i == glitch:                                    # GPS glitch: a jump 6 km away
            add_point(conn, RAHUL, trip_id, t, lat + 0.05, lon + 0.03, speed)
            continue
        if i == indoor:                                    # poor fix indoors
            add_point(conn, RAHUL, trip_id, t, lat + 0.003, lon, speed, accuracy=350)
            continue
        add_point(conn, RAHUL, trip_id, t, lat, lon, speed, battery=battery)
        if place and place.startswith("Dealer") and place not in visited:
            visited.add(place)
            far = place.endswith("Karve Nagar")         # this one re-used an old photo from elsewhere
            photo = proof_photo("visit", place + ("\n(old photo re-used)" if far else ""), (174, 62, 201))
            add_pin(conn, RAHUL, "visit", f"Visit: {place.split(': ')[1]} dealer, order taken", t + timedelta(minutes=3),
                    lat, lon, photo, exif_gap_m=8200 if far else 12)

    end_t, end_lat, end_lon = pts[-1][0], pts[-1][1], pts[-1][2]
    photo = proof_photo("end", "Odometer 45,239 km\nBack at office", (201, 42, 42))
    add_pin(conn, RAHUL, "end", "End of day", end_t, end_lat, end_lon, photo)
    conn.execute("UPDATE trips SET end_photo = ? WHERE id = ?", (photo, trip_id))
    return trip_id, end_t, end_lat, end_lon


def priya_now(conn, now):
    pts = list(drive(PRIYA_PLAN, now))
    start = now - (pts[-1][0] - now)                    # shift so the last point is "now"
    shift = start - now
    cur = conn.execute("INSERT INTO trips (device, started_at, start_lat, start_lon) VALUES (?, ?, ?, ?)",
                       (PRIYA, app.iso(start), PRIYA_PLAN[0][1], PRIYA_PLAN[0][2]))
    trip_id = cur.lastrowid
    photo = proof_photo("start", "Odometer 18,004 km\nHadapsar office", (47, 158, 68))
    conn.execute("UPDATE trips SET start_photo = ? WHERE id = ?", (photo, trip_id))
    add_pin(conn, PRIYA, "start", "Start of day", start, PRIYA_PLAN[0][1], PRIYA_PLAN[0][2], photo)
    for t, lat, lon, speed, place in pts[:-8]:          # stop 2 min before the end of the plan: still driving
        add_point(conn, PRIYA, trip_id, t + shift + timedelta(minutes=2), lat, lon, speed or 6.5, battery=64)
        if place and place.startswith("Dealer") and not getattr(priya_now, "done", False):
            priya_now.done = True
            add_pin(conn, PRIYA, "visit", "Visit: Kharadi dealer, demo given", t + shift + timedelta(minutes=5),
                    lat, lon, proof_photo("visit", place, (174, 62, 201)), exif_gap_m=9)


if __name__ == "__main__":
    with app.db() as conn:
        clear(conn)
        if "--clear" in sys.argv:
            print("demo data removed")
            sys.exit()
        now = app.now_local()
        start = now - timedelta(hours=6)
        start = start.replace(minute=(start.minute // 5) * 5, second=0)
        trip_id, end_t, lat, lon = rahul_day(conn, start)
        app.close_trip(conn, conn.execute("SELECT * FROM trips WHERE id = ?", (trip_id,)).fetchone(),
                       conn.execute("SELECT end_photo FROM trips WHERE id = ?", (trip_id,)).fetchone()[0], (lat, lon))
        conn.execute("UPDATE trips SET ended_at = ? WHERE id = ?", (app.iso(end_t), trip_id))
        priya_now(conn, now)
    print("demo day created:", RAHUL, "(finished) and", PRIYA, "(live now)")
