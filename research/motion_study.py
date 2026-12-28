"""Does motion-sensor evidence stop the replay attack that the first seven checks cannot see?

SIMULATED data, fixed seeds. Development seeds were used while designing; the reported numbers use test seeds.
    python research/motion_study.py          test days -> motion_results.json
    python research/motion_study.py dev      development days, prints only
"""

import json
import math
import os
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

import experiment as base
from experiment import HERE, LOSS, STEP, T0, trust, wilson

N = 200
DEV_SEED, TEST_SEED = 3_000_000, 7_000_000
# behaviour -> (GPS side from experiment.py, what the motion sensor feels)
KINDS = {
    "honest": ("honest", "drive"),
    "honest_handled": ("honest", "handled"),          # often picked up, used and put back while driving
    "honest_smooth": ("honest", "smooth"),            # quiet car on a good road
    "honest_no_sensor": ("honest", None),             # permission refused or no gyroscope
    "replay_table": ("adaptive_replay", "table"),     # noisy replay, phone at home on a table
    "replay_other_trip": ("adaptive_replay", "other"),   # noisy replay while driving somewhere else
    "replay_no_sensor": ("adaptive_replay", None),    # noisy replay, permission refused
    "replay_forged": ("adaptive_replay", "drive"),    # also sends the motion of the earlier day
}


def city_day(rng):
    """Like true_day, but on winding city roads: many corners between the clients."""
    here, xy, stops = np.zeros(2), [], []
    for _ in range(rng.integers(4, 7)):
        goal = rng.uniform(-6000, 6000, 2)
        while np.linalg.norm(goal - here) > 150:
            to = goal - here
            angle = math.atan2(to[1], to[0]) + rng.choice([-1, 0, 1], p=[0.35, 0.3, 0.35]) * rng.uniform(0.4, 1.1)
            leg = min(rng.uniform(200, 1200), np.linalg.norm(to))
            end, start, done, v = here + leg * np.array([math.cos(angle), math.sin(angle)]), here, 0.0, rng.uniform(4, 9)
            while done < leg:
                v = np.clip(v + rng.normal(0, 1.5), 0, 14)
                done = min(done + v * STEP, leg)
                xy.append(start + (end - start) * done / leg)
            here = end
        wait = int(rng.uniform(10, 45) * 60 / STEP)
        stops.append(len(xy) + wait // 2)
        xy += [here] * wait
    return np.array(xy), stops, (18.52, 73.85, base.M_LAT * math.cos(math.radians(18.52)))


def feel(rng, xy, how):
    """Shake and turn in every 15 s step of a phone that really follows xy."""
    n, step = len(xy), np.diff(xy, axis=0, prepend=xy[:1])
    dist, turn, heading = np.linalg.norm(step, axis=1), np.zeros(n), None
    for i in range(n):
        if dist[i] > 1:
            h = math.degrees(math.atan2(step[i][0], step[i][1]))
            if heading is not None:
                d, part = (h - heading + 180) % 360 - 180, rng.random()
                turn[i - 1] += d * part            # the corner lies somewhere between the two steps
                turn[i] += d * (1 - part)
            heading = h
    driving = dist > 0.5 * STEP
    carried = ~driving & (rng.random(n) < 0.3)     # walking around at the client
    shake = np.where(driving, rng.lognormal(-1.4 if how == "smooth" else -0.7, 0.4, n), rng.lognormal(-3.5, 0.3, n))
    shake[carried] = rng.lognormal(0.3, 0.4, carried.sum())
    turn += rng.normal(0, 4, n) + rng.normal(0, 0.03) * STEP        # noise and gyroscope drift
    turn[carried] += rng.normal(0, 90, carried.sum())
    handled = rng.random(n) < (0.12 if how == "handled" else 0.02)
    turn[handled] += rng.normal(0, 70, handled.sum())
    shake[handled] += rng.lognormal(0, 0.4, handled.sum())
    return shake, turn


def judge(job):
    kind, loss, seed = job
    gps, how = KINDS[kind]
    pts, visits, history, start, end = base.make_day(gps, loss, seed, path=city_day)
    # make_day draws the path first, so the same seed gives the same true path again
    xy = city_day(np.random.default_rng([seed, LOSS.index(loss), (base.HONEST + base.ATTACKS).index(gps)]))[0]
    rng = np.random.default_rng([seed, 99])
    if how:
        if how == "table":
            real = np.zeros_like(xy)
        elif how == "other":
            real = np.concatenate([city_day(rng)[0] for _ in range(6)])[:len(xy)]
        else:
            real = xy
        shake, turn = feel(rng, real, how)
        if how == "table":
            shake, turn = rng.lognormal(-3.5, 0.3, len(xy)), rng.normal(0, 4, len(xy))
        wrong_axis = rng.normal(0, 40, len(xy))
        sign, swap = rng.choice([-1, 1]), rng.random() < 0.5       # browsers differ in sign and axis order
        for p in pts:
            i = int((p["t"] - T0).total_seconds() // STEP)
            p["shake"] = float(shake[i])
            p["turn_a"], p["turn_b"] = (float(x) for x in ((wrong_axis[i], sign * turn[i]) if swap else (sign * turn[i], wrong_axis[i])))
    a = trust.assess(pts, visits, history, [(start, end)])
    clean, ev = trust.evidence(pts, visits, history)
    cov = min(trust.coverage(clean, start, end), trust.witnessed(clean, visits))
    before = trust.fuse(ev, cov, skip={"motion"})
    m = ev["motion"]
    return kind, loss, {"with_motion": a["verdict"], "seven_checks": before["verdict"]}, m and m[2]


def main():
    dev = "dev" in sys.argv
    jobs = [(k, q, (DEV_SEED if dev else TEST_SEED) + s) for k in KINDS for q in LOSS for s in range(50 if dev else N)]
    with ProcessPoolExecutor(max_workers=max((os.cpu_count() or 2) // 2, 1)) as ex:
        rows = list(ex.map(judge, jobs, chunksize=25))
    n, res = 50 if dev else N, {}
    for m in ("seven_checks", "with_motion"):
        print(f"\n{m}   (suspicious/unclear/verified %, for signal loss {LOSS})")
        for k in KINDS:
            line = []
            for q in LOSS:
                v = [r[2][m] for r in rows if r[0] == k and r[1] == q]
                c = {x: v.count(x) / n for x in ("suspicious", "unclear", "verified")}
                res.setdefault(m, {}).setdefault(k, {})[str(q)] = c | {"ci": wilson(v.count("suspicious"), n)}
                line.append("/".join(f"{100 * x:3.0f}" for x in c.values()))
            print(f"  {k:18}", "  ".join(line))
    if dev:
        for k in KINDS:
            print(k, [r[3] for r in rows if r[0] == k][:3])
    else:
        json.dump({"n_per_cell": N, "loss": LOSS, "rates": res}, open(os.path.join(HERE, "motion_results.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
