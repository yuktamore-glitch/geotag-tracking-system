"""Evidence-interval trust: how far can a field day be believed?

Each check looks at one kind of evidence and gives belief to "genuine" (g) and "fake" (f). What is left,
1 - g - f, is "don't know". The checks are combined with Dempster's rule, which gives an interval:

    low = belief in genuine          high = 1 - belief in fake

A WIDE interval means evidence is missing. A LOW interval means evidence contradicts the day.
So a phone without signal makes a day "unclear", never "suspicious".

Points are dicts with lat, lon, t (datetime) and optional accuracy, speed. No Flask here: easy to test.
"""

import math
from bisect import bisect_left
from collections import Counter
from datetime import timedelta
from statistics import median

from tracking import GAP_S, _dist, clean, find_gaps, haversine_m

SUSPICIOUS_F = 0.5       # belief in "fake" at or above this -> suspicious
VERIFIED_G = 0.6         # belief in "genuine" at or above this (and not suspicious) -> verified
MAX_ACC_M = 100          # same limit as the trip maths
TELEPORT_KMH = 200       # faster than this, and STAYING at the new place, is a teleport
GAP_KMH = 140            # average speed needed to cross a silent gap


def combine(masses):
    """Dempster's rule for the two outcomes genuine / fake. masses: [(g, f), ...] -> (g, f)."""
    g, f = 0.0, 0.0
    for g2, f2 in masses:
        u, u2 = 1 - g - f, 1 - g2 - f2
        k = 1 - (g * f2 + f * g2)            # what remains after removing the conflict
        g, f = (g * g2 + g * u2 + u * g2) / k, (f * f2 + f * u2 + u * f2) / k
    return g, f


def ramp(x, low, high):
    """0 below low, 1 above high, straight line between."""
    return min(max((x - low) / (high - low), 0.0), 1.0)


def coverage(pts, start=None, end=None):
    """Share of the working time in which the phone really was heard."""
    silent, total = silence(pts, start, end)
    return max(1 - silent / total, 0.0) if total > 0 else 0.0


def silence(pts, start=None, end=None):
    """(silent seconds, total seconds) between start and end."""
    if len(pts) < 2:
        total = (end - start).total_seconds() if start and end else 0
        return total, total
    start, end = min(start or pts[0]["t"], pts[0]["t"]), max(end or pts[-1]["t"], pts[-1]["t"])
    total = (end - start).total_seconds()
    silent = sum((b - a).total_seconds() for a, b in zip([start] + [p["t"] for p in pts], [p["t"] for p in pts] + [end])
                 if (b - a).total_seconds() >= GAP_S)
    return silent, total


def nearby(pts, times, v):
    """Live points within 3 minutes of a logged visit."""
    i = bisect_left(times, v["t"])
    return [p for p in pts[max(i - 20, 0):i + 20] if abs(p["t"] - v["t"]) <= timedelta(minutes=3)]


def witnessed(pts, visits):
    """Share of the logged visits at which the phone was heard."""
    times = [p["t"] for p in pts]
    return sum(bool(nearby(pts, times, v)) for v in visits) / len(visits) if visits else 1.0


# ---- the checks. Each returns (g, f, text) or None when there is nothing to judge.
def check_speed(pts):
    """The phone's own speed (from the satellite Doppler shift) must agree with the distance it moved."""
    errors = []
    for a, b in zip(pts, pts[1:]):
        dt = (b["t"] - a["t"]).total_seconds()
        if a.get("speed") is None or b.get("speed") is None or not 5 <= dt <= 60:
            continue
        moved = _dist(a, b) / dt
        if moved > 2:                                    # clearly moving, above GPS noise
            errors.append(abs((a["speed"] + b["speed"]) / 2 - moved) / moved)
    if len(errors) < 10:
        return None
    e = median(errors)
    f = 0.85 * ramp(e, 0.5, 0.9)
    return (0.0 if f else 0.35), f, f"phone speed differs from the distance moved by {e:.0%} (typical)"


def check_texture(pts):
    """Real GPS accuracy changes all the time. Fake-GPS apps often report one fixed value."""
    acc = [p["accuracy"] for p in pts if p.get("accuracy") is not None]
    if len(acc) < 30:
        return None
    common = Counter(acc).most_common(1)[0][1] / len(acc)
    f = 0.6 * ramp(common, 0.8, 0.98)
    return (0.0 if f else 0.2), f, f"the most common accuracy value covers {common:.0%} of the points"


def check_teleport(pts):
    """A GPS glitch jumps away and comes back. A teleport stays at the new place."""
    if len(pts) < 10:
        return None
    n = 0
    for i in range(3, len(pts) - 3):
        a, b = pts[i - 1], pts[i]
        dt = max((b["t"] - a["t"]).total_seconds(), 1)
        d = _dist(a, b)
        if d < 500 or dt >= GAP_S or d / dt * 3.6 <= TELEPORT_KMH:
            continue
        settled = all(_dist(b, p) < d / 2 for p in pts[i + 1:i + 4]) and all(_dist(a, p) < d / 2 for p in pts[i - 3:i - 1])
        n += settled
    return (0.0 if n else 0.2), (0.0 if not n else 0.75 if n == 1 else 0.9), f"{n} impossible jump(s) that did not come back"


def check_gaps(pts):
    """Silence is never evidence of cheating, unless crossing the gap was impossible."""
    speeds = [g["jump_km"] / (g["duration_s"] / 3600) for g in find_gaps(pts)]
    if not speeds or max(speeds) <= GAP_KMH:
        return None
    return 0.0, 0.8, f"needed {max(speeds):.0f} km/h to cross a silent gap"


def check_photos(visits):
    """The GPS tag inside a proof photo must match where the phone was."""
    gaps = [v["exif_gap_m"] for v in visits if v.get("exif_gap_m") is not None]
    if not gaps:
        return None
    worst = max(gaps)
    f = 0.85 * ramp(worst, 500, 2000)
    return (0.0 if f else 0.4), f, f"photo GPS tag is up to {worst:,.0f} m from the phone"


def check_visits(pts, visits):
    """A logged visit must lie on the live track at that moment."""
    times, off = [p["t"] for p in pts], []
    for v in visits:
        near = nearby(pts, times, v)
        if near:
            off.append(min(haversine_m(v["lat"], v["lon"], p["lat"], p["lon"]) for p in near))
    if not off:
        return None
    worst = max(off)
    f = 0.8 * ramp(worst, 300, 1500)
    return (0.0 if f else 0.3), f, f"visits are up to {worst:,.0f} m from the live track"


def cell(p):
    return round(p["lat"], 5), round(p["lon"], 5)        # about 1 metre


def check_replay(pts, history):
    """The same road is normal, the same metres are not: a real drive never repeats exactly."""
    moving = [b for a, b in zip(pts, pts[1:]) if _dist(a, b) > 30]
    if len(moving) < 20 or not history:
        return None
    share = sum(cell(p) in history for p in moving) / len(moving)
    f = 0.9 * ramp(share, 0.15, 0.5)
    return (0.0 if f else 0.2), f, f"{share:.0%} of the moving points repeat an earlier day to the metre"


def blocks(pts, min_s=15, min_m=60, max_s=90):
    """Join neighbouring points until they are far enough apart to give a reliable direction.
    Returns runs of blocks without holes: [[{moved, seconds, bearing, shake, turn_a, turn_b}, ...], ...]"""
    runs, run, a, parts = [], [], None, []
    for p in pts:
        if a is None:
            a = p
            continue
        parts.append((p, (p["t"] - (parts[-1][0] if parts else a)["t"]).total_seconds()))
        s, d = (p["t"] - a["t"]).total_seconds(), _dist(a, p)
        if s > max_s and d >= min_m or p.get("shake") is None or p.get("turn_a") is None or p.get("turn_b") is None:
            if run:                                  # a hole: start again after it
                runs.append(run)
            run, a, parts = [], p, []
            continue
        if s >= min_s and (d >= min_m or s >= max_s):
            y = math.radians(p["lat"] - a["lat"])
            x = math.radians(p["lon"] - a["lon"]) * math.cos(math.radians(a["lat"]))
            run.append({"moved": d, "seconds": s, "bearing": math.degrees(math.atan2(x, y)),
                        "shake": sum(q["shake"] * dt for q, dt in parts) / s,
                        "turn_a": sum(q["turn_a"] for q, _ in parts), "turn_b": sum(q["turn_b"] for q, _ in parts)})
            a, parts = p, []
    return runs + [run] if run else runs


def correlation(xs, ys):
    mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
    sx, sy = sum((x - mx) ** 2 for x in xs), sum((y - my) ** 2 for y in ys)
    return sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / math.sqrt(sx * sy) if sx and sy else 0.0


STILL_SHAKE = 0.12      # m/s2; a phone lying on a table stays below this
FAST_MS = 3             # only judge blocks in which GPS claims a real drive


def check_motion(pts):
    """When GPS says "driving", the phone must shake, and it must turn when the route turns.

    The turn is measured around gravity, so the phone may lie in any position. Browsers disagree about the
    axis names and the sign, so both axis orders are tried and only the strength of the agreement counts."""
    runs = blocks(clean(pts)[0])                       # without GPS glitches: a jump looks like two sharp corners
    drive = [b for r in runs for b in r if b["moved"] / b["seconds"] > FAST_MS]
    if len(drive) < 20:
        return None
    still = sum(b["shake"] < STILL_SHAKE for b in drive) / len(drive)
    f_still = 0.9 * ramp(still, 0.3, 0.7)
    route, turn_a, turn_b = [], [], []
    for r in runs:
        for a, b in zip(r, r[1:]):
            if min(a["moved"] / a["seconds"], b["moved"] / b["seconds"]) > FAST_MS:
                corner = (b["bearing"] - a["bearing"] + 180) % 360 - 180
                if abs(corner) > 150:                  # a U-turn: left or right can't be told apart
                    continue
                route.append(corner)
                for name, out in (("turn_a", turn_a), ("turn_b", turn_b)):
                    out.append((a[name] + b[name]) / 2)
    text = f"the phone lay still in {still:.0%} of the driving"
    if sum(abs(x) > 30 for x in route) < 12:           # too few corners to compare
        return (0.0 if f_still else 0.25), f_still, text
    agree = max(abs(correlation(route, turn_a)), abs(correlation(route, turn_b)))
    f_turn = 0.85 * ramp(-agree, -0.25, -0.15)
    f = max(f_still, f_turn)
    return (0.0 if f else 0.45), f, f"{text}; turns agree with the route by {agree:.0%}"


CHECKS = {
    "speed": "Speed agrees", "texture": "Natural GPS signal", "teleport": "No teleports", "gaps": "Gaps are possible",
    "photos": "Photos match", "visits": "Visits on route", "replay": "Not a replay",
    "motion": "Phone moved like the route",
}


def evidence(points, visits=(), history=frozenset()):
    """Run every check. Returns {name: (g, f, text) or None}."""
    pts, last = [], None
    for p in sorted(points, key=lambda q: q["t"]):
        if (p.get("accuracy") or 0) <= MAX_ACC_M and (last is None or p["t"] > last):
            pts.append(p)
            last = p["t"]
    return pts, {"speed": check_speed(pts), "texture": check_texture(pts), "teleport": check_teleport(pts),
                 "gaps": check_gaps(pts), "photos": check_photos(visits), "visits": check_visits(pts, visits),
                 "replay": check_replay(pts, history), "motion": check_motion(pts)}


def verdict(g, f):
    return "suspicious" if f >= SUSPICIOUS_F else "verified" if g >= VERIFIED_G else "unclear"


def assess(points, visits=(), history=frozenset(), trips=()):
    """Trust interval for one day. trips: [(start, end), ...], so a break between two trips isn't "silence"."""
    pts, found = evidence(points, visits, history)
    parts = [silence([p for p in pts if s <= p["t"] <= e], s, e) for s, e in trips] or [silence(pts)]
    silent, total = sum(p[0] for p in parts), sum(p[1] for p in parts)
    cov = max(1 - silent / total, 0.0) if total > 0 else 0.0
    return fuse(found, min(cov, witnessed(pts, visits)))


def fuse(found, cov, discount=True, skip=()):
    """Checks + coverage -> interval. `discount` and `skip` exist for the ablation study in research/."""
    masses, reasons = [], []
    for name, r in found.items():
        if name in skip:
            continue
        if r is None:
            reasons.append({"check": name, "title": CHECKS[name], "result": "unknown", "text": "nothing to judge"})
            continue
        g, f, text = r
        masses.append((g, f))
        reasons.append({"check": name, "title": CHECKS[name], "result": "bad" if f >= 0.3 else "ok",
                        "text": text, "g": round(g, 3), "f": round(f, 3)})
    g, f = combine(masses)
    if discount:
        g *= cov              # evidence can only vouch for the part of the day it covers
    return {"low": round(g, 3), "high": round(1 - f, 3), "coverage": round(cov, 3), "verdict": verdict(g, f),
            "reasons": reasons}
