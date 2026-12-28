"""Compare the app's verdicts with what volunteers really did.

    .venv\\Scripts\\python.exe research\\field_study.py study\\private\\log.csv
    (another database:  ... log.csv path\\to\\geotag.db)

Reads the log (see study/README.md) and a temporary COPY of the database, so your data is never changed.
Writes field_results.json next to the log. It holds participant codes, dates, phone models and verdicts,
but no names, vehicles or positions.
"""

import csv
import json
import math
import os
import sqlite3
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
COLUMNS = ["participant", "vehicle", "date", "behaviour", "followed_plan", "phone", "notes"]
HONEST = {"honest", "honest_poor_signal", "honest_no_sensor"}
MISSING = {"phone_off"}                      # should be "unclear": nobody can know what happened
DISHONEST = {"old_photo", "fake_gps", "replay_table", "replay_other_trip"}

# Runs in its own process, because the app opens its database as soon as it is imported.
WORKER = """
import json, sys
from datetime import date
import app
out = []
for device, day in json.load(sys.stdin):
    with app.db() as conn:
        n = conn.execute("SELECT COUNT(*) FROM locations WHERE device = ? AND substr(recorded_at, 1, 10) = ?", (device, day)).fetchone()[0]
        out.append({"points": n, "trust": app.day_trust(conn, device, date.fromisoformat(day)) if n else None})
print(json.dumps(out))
"""


def read_log(path):
    with open(path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        if reader.fieldnames != COLUMNS:
            raise SystemExit(f"The first line of the log must be: {','.join(COLUMNS)}")
        rows = list(reader)
    for i, r in enumerate(rows, 2):
        r.update({k: (v or "").strip() for k, v in r.items() if k})
        try:
            date.fromisoformat(r["date"])
        except ValueError:
            raise SystemExit(f"line {i}: write the date as YYYY-MM-DD, not {r['date']!r}")
        if r["behaviour"] not in HONEST | MISSING | DISHONEST:
            raise SystemExit(f"line {i}: unknown behaviour {r['behaviour']!r}")
        if r["followed_plan"] not in ("yes", "no"):
            raise SystemExit(f"line {i}: followed_plan must be yes or no")
    return rows


def wilson(k, n, z=1.96):
    """95% confidence interval of a share, in percent. Honest about small samples."""
    p, d = k / n, 1 + z * z / n
    mid, half = (p + z * z / (2 * n)) / d, z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(100 * max(mid - half, 0), 1), round(100 * min(mid + half, 1), 1)]


def judge(db_path, wanted):
    if not os.path.exists(db_path):
        raise SystemExit(f"No database at {db_path}")
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        copy = os.path.join(tmp, "copy.db")
        src, dst = sqlite3.connect(db_path), sqlite3.connect(copy)
        src.backup(dst)
        src.close()
        dst.execute("DROP TABLE IF EXISTS day_cache")         # judge every day again with the present code
        dst.commit()
        dst.close()
        env = {**os.environ, "DB_PATH": copy, "UPLOAD_DIR": os.path.join(tmp, "uploads"), "SECRET_KEY": "study"}
        r = subprocess.run([sys.executable, "-c", WORKER], input=json.dumps(wanted), cwd=ROOT, env=env,
                           capture_output=True, text=True)
    if r.returncode:
        raise SystemExit(r.stderr)
    return json.loads(r.stdout.splitlines()[-1])


def analyse(log, db_path):
    rows = read_log(log)
    seen = Counter((r["vehicle"], r["date"]) for r in rows if r["followed_plan"] == "yes")
    days, skipped = [], []
    for r, res in zip(rows, judge(db_path, [[r["vehicle"], r["date"]] for r in rows])):
        base = {k: r[k] for k in ("participant", "date", "behaviour", "phone")}
        if r["followed_plan"] == "no":
            skipped.append({**base, "why": "plan not followed"})
        elif seen[(r["vehicle"], r["date"])] > 1:
            skipped.append({**base, "why": "two behaviours for one vehicle on one day can't be told apart"})
        elif not res["points"]:
            skipped.append({**base, "why": "no GPS points in the database"})
        else:
            t = res["trust"]
            days.append({**base, "points": res["points"], **{k: t[k] for k in ("verdict", "low", "high", "coverage")},
                         "checks": {c["check"]: [c["result"], c["text"]] for c in t["reasons"]}})
    groups = defaultdict(list)
    for d in days:
        groups[d["behaviour"]].append(d["verdict"])
    table = {b: {"days": len(v), **{x: v.count(x) for x in ("suspicious", "unclear", "verified")}} for b, v in groups.items()}

    def share(kinds, verdict):
        v = [d["verdict"] for d in days if d["behaviour"] in kinds]
        return {"count": v.count(verdict), "of": len(v), "ci95_percent": wilson(v.count(verdict), len(v))} if v else None
    return {"days": days, "skipped": skipped, "by_behaviour": table,
            "honest_accused": share(HONEST, "suspicious"), "dishonest_found": share(DISHONEST, "suspicious"),
            "phone_off_cleared": share(MISSING, "verified")}


def main():
    if not 2 <= len(sys.argv) <= 3:
        raise SystemExit(__doc__)
    log = sys.argv[1]
    out = analyse(log, sys.argv[2] if len(sys.argv) == 3 else os.path.join(ROOT, "geotag.db"))
    path = os.path.join(os.path.dirname(os.path.abspath(log)), "field_results.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(out, f, indent=1)
    print(f"{'behaviour':<20}{'days':>5}{'suspicious':>12}{'unclear':>9}{'verified':>10}")
    for b, t in out["by_behaviour"].items():
        print(f"{b:<20}{t['days']:>5}{t['suspicious']:>12}{t['unclear']:>9}{t['verified']:>10}")
    for name in ("honest_accused", "dishonest_found", "phone_off_cleared"):
        if out[name]:
            r = out[name]
            print(f"{name}: {r['count']} of {r['of']}  (95% interval {r['ci95_percent'][0]}-{r['ci95_percent'][1]}%)")
    print("\nMotion check, day by day (use this to see whether the limits fit real rides):")
    for d in out["days"]:
        print(f"  {d['participant']} {d['date']} {d['behaviour']}: {d['checks']['motion'][1]}")
    for s in out["skipped"]:
        print(f"skipped {s['participant']} {s['date']} {s['behaviour']}: {s['why']}")
    print("\nSaved", path)


if __name__ == "__main__":
    main()
