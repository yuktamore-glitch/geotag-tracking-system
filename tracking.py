"""Trip maths: clean noisy GPS points, then work out distance, stops, moving time and speeds.

Every point is a dict with at least: lat, lon, t (datetime). Optional: accuracy (metres).
"""

import math

EARTH_RADIUS_M = 6_371_000

MAX_ACCURACY_M = 100     # ignore fixes whose error circle is bigger than this
MAX_SPEED_KMH = 180      # a jump faster than this between two fixes is a GPS glitch
MIN_MOVE_M = 15          # movement smaller than this is treated as GPS jitter, not travel
STOP_RADIUS_M = 60       # staying inside this circle ...
STOP_MIN_S = 5 * 60      # ... for at least this long counts as a stop
GAP_S = 10 * 60          # no point for longer than this = tracking was off (phone off, app closed...)


def haversine_m(lat1, lon1, lat2, lon2):
    """Distance in metres between two lat/lon points along the Earth's surface."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_RADIUS_M * math.asin(math.sqrt(h))


def _dist(a, b):
    return haversine_m(a["lat"], a["lon"], b["lat"], b["lon"])


def clean(points):
    """Drop inaccurate fixes, duplicates and impossible jumps. Returns (kept, dropped_count)."""
    kept = []
    for p in sorted(points, key=lambda q: q["t"]):
        acc = p.get("accuracy")
        if acc is not None and acc > MAX_ACCURACY_M:
            continue
        if kept:
            prev = kept[-1]
            dt = (p["t"] - prev["t"]).total_seconds()
            if dt <= 0:
                continue
            if _dist(prev, p) / dt * 3.6 > MAX_SPEED_KMH:
                continue
        kept.append(p)
    return kept, len(points) - len(kept)


def find_stops(pts, radius_m=STOP_RADIUS_M, min_s=STOP_MIN_S):
    """Places where the vehicle stayed within radius_m for at least min_s seconds."""
    stops, i = [], 0
    while i < len(pts):
        j = i
        while j + 1 < len(pts) and _dist(pts[i], pts[j + 1]) <= radius_m:
            j += 1
        duration = (pts[j]["t"] - pts[i]["t"]).total_seconds()
        if duration >= min_s:
            group = pts[i:j + 1]
            stops.append({
                "lat": sum(p["lat"] for p in group) / len(group),
                "lon": sum(p["lon"] for p in group) / len(group),
                "start": pts[i]["t"],
                "end": pts[j]["t"],
                "duration_s": int(duration),
                "first_index": i,
                "last_index": j,
            })
            i = j + 1
        else:
            i += 1
    return stops


def find_gaps(pts, gap_s=GAP_S):
    """Periods when the phone sent nothing. jump_km = how far it moved meanwhile (straight line)."""
    gaps = []
    for a, b in zip(pts, pts[1:]):
        dt = (b["t"] - a["t"]).total_seconds()
        if dt >= gap_s:
            gaps.append({"start": a["t"], "end": b["t"], "duration_s": int(dt),
                         "jump_km": round(_dist(a, b) / 1000, 3),
                         "from": [a["lat"], a["lon"]], "to": [b["lat"], b["lon"]]})
    return gaps


def summarize(points):
    """Full day/trip summary from raw points."""
    pts, dropped = clean(points)
    empty = {"points_used": 0, "points_dropped": dropped, "distance_km": 0.0, "duration_s": 0,
             "moving_s": 0, "stopped_s": 0, "gap_s": 0, "max_kmh": 0.0, "avg_kmh": 0.0,
             "start": None, "end": None, "stops": [], "gaps": [], "route": []}
    if not pts:
        return empty

    stops = find_stops(pts)
    in_stop = set()
    for s in stops:
        in_stop.update(range(s["first_index"], s["last_index"] + 1))

    # Distance: only count a move once we are MIN_MOVE_M away from the last counted point
    # (the "anchor"). This stops GPS jitter from adding fake kilometres while standing still.
    distance_m, max_kmh = 0.0, 0.0
    anchor = 0
    for k in range(1, len(pts)):
        if k in in_stop and anchor in in_stop:
            anchor = k
            continue
        d = _dist(pts[anchor], pts[k])
        if d >= MIN_MOVE_M:
            dt = (pts[k]["t"] - pts[anchor]["t"]).total_seconds()
            distance_m += d
            if dt >= 5:
                max_kmh = max(max_kmh, d / dt * 3.6)
            anchor = k

    duration_s = int((pts[-1]["t"] - pts[0]["t"]).total_seconds())
    stopped_s = sum(s["duration_s"] for s in stops)
    gaps = find_gaps(pts)
    gap_s = sum(g["duration_s"] for g in gaps)          # unknown time: neither moving nor stopped
    moving_s = max(duration_s - stopped_s - gap_s, 0)
    distance_km = distance_m / 1000

    for s in stops:
        s.pop("first_index"), s.pop("last_index")

    return {
        "points_used": len(pts),
        "points_dropped": dropped,
        "distance_km": round(distance_km, 3),
        "duration_s": duration_s,
        "moving_s": moving_s,
        "stopped_s": stopped_s,
        "max_kmh": round(max_kmh, 1),
        "avg_kmh": round(distance_km / (moving_s / 3600), 1) if moving_s else 0.0,
        "start": {"t": pts[0]["t"], "lat": pts[0]["lat"], "lon": pts[0]["lon"]},
        "end": {"t": pts[-1]["t"], "lat": pts[-1]["lat"], "lon": pts[-1]["lon"]},
        "stops": stops,
        "gaps": gaps,
        "gap_s": gap_s,
        "route": [[p["lat"], p["lon"]] for p in pts],
    }


def geofence_visits(pts, client, min_s=2 * 60, away_s=5 * 60):
    """When was the vehicle inside a client's circle? pts must be cleaned. Leaving for less than away_s
    (GPS jitter at the edge) doesn't end a visit; passing by for less than min_s isn't one."""
    visits = []
    for p in pts:
        if haversine_m(p["lat"], p["lon"], client["lat"], client["lon"]) > client["radius_m"]:
            continue
        if visits and (p["t"] - visits[-1]["leave"]).total_seconds() <= away_s:
            visits[-1]["leave"] = p["t"]
        else:
            visits.append({"arrive": p["t"], "leave": p["t"]})
    return [{**v, "client": client["name"], "duration_s": int((v["leave"] - v["arrive"]).total_seconds())}
            for v in visits if (v["leave"] - v["arrive"]).total_seconds() >= min_s]
