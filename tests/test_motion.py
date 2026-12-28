"""Tests for the motion-sensor evidence."""

import math
import random
import unittest
from datetime import timedelta

import trust
from tests.test_app import Base, geo
from tests.test_insights import T0


def winding(minutes=150, seed=1, motion="real", sign=1, swap=False):
    """A drive with a corner about every minute, and what the phone felt."""
    rng = random.Random(seed)
    lat, lon, head, out = 18.5, 73.85, 0.0, []
    for i in range(minutes * 4):
        turn = rng.choice([-80, -50, 50, 80]) if i % 5 == 4 else 0
        head += turn
        lat += 100 * math.cos(math.radians(head)) / 111_195
        lon += 100 * math.sin(math.radians(head)) / 105_400
        p = {"lat": lat, "lon": lon, "t": T0 + timedelta(seconds=15 * i), "accuracy": 5 + rng.random() * 9, "speed": 6.7,
             "shake": rng.uniform(0.3, 0.8), "turn_a": None, "turn_b": None}
        felt = {"real": turn, "table": 0, "other": rng.choice([-80, 0, 0, 0, 80])}.get(motion, 0) + rng.gauss(0, 4)
        p["turn_a"], p["turn_b"] = (rng.gauss(0, 40), sign * felt) if swap else (sign * felt, rng.gauss(0, 40))
        if motion == "table":
            p["shake"] = 0.03
        if motion is None:
            p.update(shake=None, turn_a=None, turn_b=None)
        out.append(p)
    return out


class MotionTests(unittest.TestCase):
    def test_real_drive_agrees_whatever_the_browser_calls_the_axes(self):
        for sign in (1, -1):
            for swap in (False, True):
                g, f, text = trust.check_motion(winding(sign=sign, swap=swap))
                self.assertEqual((g, f), (0.45, 0.0), text)

    def test_phone_on_a_table_is_suspicious(self):
        self.assertEqual(trust.assess(winding(motion="table"))["verdict"], "suspicious")

    def test_phone_on_another_trip_is_suspicious(self):
        self.assertEqual(trust.assess(winding(motion="other"))["verdict"], "suspicious")

    def test_no_sensor_is_unknown_not_bad(self):
        self.assertIsNone(trust.check_motion(winding(motion=None)))
        self.assertIsNone(trust.check_motion([]))

    def test_one_gps_glitch_does_not_matter(self):
        pts = winding()
        for i in (50, 200, 350):
            pts[i] = {**pts[i], "lat": pts[i]["lat"] + 0.03}
        self.assertEqual(trust.check_motion(pts)[1], 0.0)


class MotionSiteTests(Base):
    def test_summary_is_stored_and_reported(self):
        p = {**self.point(geo.now_local(), 18.5), "shake": 0.4, "turn_a": -12.5, "turn_b": "x"}
        self.client("asha").post("/api/location", json={"points": [p, self.point(geo.now_local(), 18.6)]})
        with geo.db() as conn:
            rows = [tuple(r) for r in conn.execute("SELECT shake, turn_a, turn_b FROM locations ORDER BY id")]
        self.assertEqual(rows, [(0.4, -12.5, None), (None, None, None)])
        rep = self.client("meena").get("/api/report?device=VAN 1").json
        self.assertIn("motion", [r["check"] for r in rep["trust"]["reasons"]])


if __name__ == "__main__":
    unittest.main()
