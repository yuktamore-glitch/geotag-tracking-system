"""Simulation study for the trust interval. Writes results.json and the paper's figures.

All data here is SIMULATED (see the paper's limitations). Seeds are fixed, so the numbers can be repeated:
    python research/experiment.py
"""

import json
import math
import os
import sys
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timedelta

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import trust  # noqa: E402
from tracking import find_gaps  # noqa: E402

T0 = datetime(2026, 1, 5, 9)
M_LAT = 111_195.0
STEP = 15
LOSS = [0.0, 0.2, 0.4, 0.6]
ATTACKS = ["constant_mock", "teleport", "replay", "old_photo", "remote_visit", "phone_off", "adaptive_replay"]
HONEST = ["honest", "honest_glitchy", "honest_no_speed"]
N = 200                      # days per cell in the final test
N_DEV = 100                  # days per cell used while designing, and to tune the baselines
DEV_SEED, TEST_SEED = 1000, 500_000


def true_day(rng):
    """True positions every 15 s: drive between random clients with changing speed, wait at each one."""
    lat0, lon0 = 18.52, 73.85
    m_lon = M_LAT * math.cos(math.radians(lat0))
    here, xy, stops = np.zeros(2), [], []
    for k in range(rng.integers(4, 7)):
        goal = rng.uniform(-7000, 7000, 2)
        mid = (here + goal) / 2 + rng.normal(0, 900, 2)          # a bend, because roads aren't straight
        for a, b in ((here, mid), (mid, goal)):
            d, done = np.linalg.norm(b - a), 0.0
            v = rng.uniform(5, 10)
            while done < d:
                v = np.clip(v + rng.normal(0, 1.2), 0.5, 15)
                done = min(done + v * STEP, d)
                xy.append(a + (b - a) * done / max(d, 1))
        wait = int(rng.uniform(10, 45) * 60 / STEP)
        stops.append(len(xy) + wait // 2)
        xy += [goal] * wait
        here = goal
    return np.array(xy), stops, (lat0, lon0, m_lon)


def observe(rng, xy, sigma=4.0, speed=True, glitch=0.001):
    """What a phone reports: slowly drifting error, changing accuracy, a slightly noisy speed."""
    n, e = len(xy), np.zeros((len(xy), 2))
    for i in range(1, n):
        e[i] = 0.9 * e[i - 1] + rng.normal(0, sigma * math.sqrt(1 - 0.81), 2)
    seen = xy + e
    for i in np.flatnonzero(rng.random(n) < glitch):
        seen[i] = seen[i] + rng.normal(0, 2500, 2)
    v = np.r_[0, np.linalg.norm(np.diff(xy, axis=0), axis=1) / STEP]
    v = np.abs(v + rng.normal(0, 0.4, n)) if speed else [None] * n
    return seen, np.round(rng.lognormal(2.1, 0.45, n), 1), v


def lose_signal(rng, n, share):
    """Remove whole silent periods (12-40 min) until about `share` of the day is gone."""
    keep = np.ones(n, bool)
    while 1 - keep.mean() < share:
        i = rng.integers(0, n)
        keep[i:i + int(rng.uniform(12, 40) * 60 / STEP)] = False
    return keep


def make_day(kind, loss, seed, path=true_day):
    rng = np.random.default_rng([seed, LOSS.index(loss), (HONEST + ATTACKS).index(kind)])
    xy, stops, geo = path(rng)
    history, exif = set(), rng.random() < 0.5          # many browsers strip a photo's GPS tag
    # every worker has an earlier real day on the same roads
    old, old_acc, old_v = observe(rng, xy)
    seen, acc, v = observe(rng, xy, glitch=0.01 if kind == "honest_glitchy" else 0.001,
                           sigma=8 if kind == "honest_glitchy" else 4, speed=kind != "honest_no_speed")
    visit_at, gaps = [seen[s] for s in stops], [abs(rng.normal(0, 40)) for _ in stops]
    drop = np.zeros(len(xy), bool)
    if kind == "constant_mock":                        # simple fake-GPS app: smooth line, fixed accuracy, no speed
        seen, acc, v = xy.copy(), np.full(len(xy), 5.0), np.zeros(len(xy))
        visit_at = [seen[s] for s in stops]
        gaps = [np.linalg.norm(xy[s]) for s in stops]  # the photo is taken at home (0, 0)
    elif kind == "teleport":                           # stays at home, switches fake GPS on for each visit
        home, h_acc, h_v = observe(rng, np.zeros_like(xy))
        for s in stops:
            home[s - 20:s + 20] += xy[s]
        seen, acc, v = home, h_acc, h_v
        visit_at = [seen[s] for s in stops]
        gaps = [np.linalg.norm(xy[s]) for s in stops]
    elif kind in ("replay", "adaptive_replay"):        # plays an earlier real day again, at home
        seen, acc, v = old.copy(), old_acc, old_v
        if kind == "adaptive_replay":                  # knows the checks: adds noise, never sends tagged photos
            seen, exif = seen + rng.normal(0, 4, seen.shape), False
        visit_at = [seen[s] for s in stops]
        gaps = [np.linalg.norm(xy[s]) for s in stops]
    elif kind == "old_photo":                          # really drives, but one photo is from another place
        exif, gaps[-1] = True, rng.uniform(1500, 9000)
    elif kind == "remote_visit":                       # logs one visit through the API with invented coordinates
        a = rng.uniform(0, 2 * math.pi)
        visit_at[-1] = visit_at[-1] + rng.uniform(1000, 5000) * np.array([math.cos(a), math.sin(a)])
        exif = False
    elif kind == "phone_off":                          # switches the phone off for private trips: 45% of the day
        s = rng.integers(0, int(len(xy) * 0.5))
        drop[s:s + int(len(xy) * 0.45)] = True
    lat0, lon0, m_lon = geo
    ll = lambda p: (float(lat0 + p[1] / M_LAT), float(lon0 + p[0] / m_lon))   # noqa: E731
    keep = lose_signal(rng, len(xy), loss) & ~drop
    pts = [{"lat": ll(seen[i])[0], "lon": ll(seen[i])[1], "t": T0 + timedelta(seconds=STEP * int(i)),
            "accuracy": float(acc[i]), "speed": None if v[i] is None else float(v[i])} for i in np.flatnonzero(keep)]
    visits = [{"lat": ll(p)[0], "lon": ll(p)[1], "t": T0 + timedelta(seconds=STEP * int(s)),
               "exif_gap_m": float(g) if exif else None} for p, s, g in zip(visit_at, stops, gaps)]
    history = {trust.cell({"lat": ll(p)[0], "lon": ll(p)[1]}) for p in old}
    return pts, visits, history, T0, T0 + timedelta(seconds=STEP * len(xy))


def judge(job):
    """Verdict of every method for one simulated day."""
    kind, loss, seed = job
    pts, visits, history, start, end = make_day(kind, loss, seed)
    out = {}
    clean, ev = trust.evidence(pts, visits, history)
    ev.pop("motion")                    # added later and studied separately in motion_study.py
    time_cov = trust.coverage(clean, start, end)
    cov = min(time_cov, trust.witnessed(clean, visits))
    a = trust.fuse(ev, cov)
    out["interval"] = a["verdict"]
    out["no_discount"] = trust.fuse(ev, cov, discount=False)["verdict"]
    bad = sum(1 for r in ev.values() if r and r[1] >= 0.3)
    gaps = len(find_gaps(sorted(pts, key=lambda p: p["t"])))
    # any warning on the report page (the earlier version of this system warned about every gap)
    out["any_warning"] = "suspicious" if bad or gaps else "verified"
    # one number: average of the checks, where missing evidence and lost time count against the worker
    parts = [0.0 if r is None or r[1] >= 0.3 else 1.0 for n, r in ev.items() if n != "gaps"] + [time_cov]
    average = sum(parts) / len(parts)
    # any failed check, silence ignored, but no way to say "unclear"
    out["any_failed_check"] = "suspicious" if bad else "verified"
    for name in ev:
        out["without_" + name] = trust.fuse(ev, cov, skip={name})["verdict"]
    return kind, loss, out, a["high"] - a["low"], average, [x for r in ev.values() for x in ((r[1], 0.0) if r else (0.0, 1.0))] + [time_cov]


def wilson(k, n):
    p, z = k / n, 1.96
    c, h = (p + z * z / (2 * n)), z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return [round((c - h) / (1 + z * z / n), 4), round((c + h) / (1 + z * z / n), 4)]


def tune_average(dev):
    """Best cut-off for the average score: highest balanced accuracy on the development days."""
    fake = np.array([r[0] in ATTACKS for r in dev])
    score = np.array([r[4] for r in dev])
    return max(np.arange(0.3, 1.0, 0.01), key=lambda c: (score[fake] < c).mean() + (score[~fake] >= c).mean())


def train_classifier(dev):
    """Logistic regression on the same evidence. It learns from labelled attacks, which a real company
    would not have. The two attacks that leave no trace are left out, because they only add noise."""
    rows = [r for r in dev if r[0] not in ("phone_off", "adaptive_replay")]
    x = np.array([r[5] + [1.0] for r in rows])
    y = np.array([r[0] in ATTACKS for r in rows], float)
    weight = np.where(y == 1, 0.5 / y.mean(), 0.5 / (1 - y.mean()))
    w = np.zeros(x.shape[1])
    for _ in range(4000):
        p = 1 / (1 + np.exp(-x @ w))
        w -= 0.5 * (x.T @ (weight * (p - y)) / len(y) + 1e-3 * w)
    return w


def main():
    cells = [(k, q) for k in HONEST + ATTACKS for q in LOSS]
    jobs = [(k, q, DEV_SEED + s) for k, q in cells for s in range(N_DEV)]
    n_dev = len(jobs)
    jobs += [(k, q, TEST_SEED + s) for k, q in cells for s in range(N)]
    with ProcessPoolExecutor(max_workers=max((os.cpu_count() or 2) // 2, 1)) as ex:
        rows = list(ex.map(judge, jobs, chunksize=50))
    dev, rows = rows[:n_dev], rows[n_dev:]
    cut, w = tune_average(dev), train_classifier(dev)
    for r in rows:
        r[2]["average_score"] = "suspicious" if r[4] < cut else "verified"
        r[2]["classifier"] = "suspicious" if np.dot(r[5] + [1.0], w) > 0 else "verified"
    methods = [m for m in rows[0][2] if not m.startswith("without_")] + [m for m in rows[0][2] if m.startswith("without_")]
    res = {"n_per_cell": N, "n_dev": N_DEV, "average_cut": round(float(cut), 2), "loss": LOSS, "rates": {}, "width": {}}
    for m in methods:
        for k in HONEST + ATTACKS:
            for q in LOSS:
                v = [r[2][m] for r in rows if r[0] == k and r[1] == q]
                res["rates"].setdefault(m, {}).setdefault(k, {})[str(q)] = {
                    x: v.count(x) / N for x in ("suspicious", "unclear", "verified")} | {"ci": wilson(v.count("suspicious"), N)}
    for q in LOSS:
        res["width"][str(q)] = float(np.mean([r[3] for r in rows if r[0] == "honest" and r[1] == q]))
    with open(os.path.join(HERE, "results.json"), "w") as f:
        json.dump(res, f, indent=1)
    for m in [m for m in methods if not m.startswith("without_")]:
        print(f"\n{m}   (suspicious/unclear/verified %, for signal loss {LOSS})")
        for k in HONEST + ATTACKS:
            print(f"  {k:17}", "  ".join("/".join(f"{100 * res['rates'][m][k][str(q)][x]:3.0f}" for x in ("suspicious", "unclear", "verified")) for q in LOSS))
    print("\nablation: suspicious %, averaged over loss")
    for m in ["interval"] + [m for m in methods if m.startswith("without_")]:
        print(f"  {m:17}", {k: round(100 * np.mean([res["rates"][m][k][str(q)]["suspicious"] for q in LOSS])) for k in ATTACKS})
    print("width", res["width"], "cut", cut)


if __name__ == "__main__":
    main()
