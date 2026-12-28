"""Tests for taps that reach the server late or twice, and for the field-study script."""

import csv
import io
import json
import os
import sys
import tempfile
import unittest
from datetime import timedelta

from tests.test_app import Base, geo

sys.path.insert(0, os.path.join(geo.BASE_DIR, "research"))
import field_study  # noqa: E402

MIN = 60_000
POS = {"lat": 18.5, "lon": 73.85}


class OfflineTests(Base):
    def setUp(self):
        super().setUp()
        with geo.db() as conn:
            conn.execute("DELETE FROM sent_events")
        self.c = self.client("asha")

    def tap(self, url, minutes=0, event=None, **data):
        return self.c.post(url, data={**POS, "age_ms": minutes * MIN, **({"event_id": event} if event else {}), **data})

    def test_whole_day_sent_in_the_evening_keeps_its_real_times(self):
        now = geo.now_local()
        for url, ago in (("/api/trip/start", 180), ("/api/visit", 100), ("/api/trip/end", 60)):
            self.assertLess(self.tap(url, ago, f"e{ago}", photo=(io.BytesIO(b"x"), "p.jpg")).status_code, 300)
        pts = [self.point(now - timedelta(minutes=170 - i), 18.5 + i * 0.005) for i in range(5)]
        self.c.post("/api/location", json={"points": pts})
        trip = self.one("SELECT * FROM trips")
        for col, ago in (("started_at", 180), ("ended_at", 60)):
            self.assertAlmostEqual((now - geo.parse_iso(trip[col])).total_seconds(), ago * 60, delta=5)
        self.assertAlmostEqual(trip["distance_km"], 2.22, delta=0.05)
        visit = self.one("SELECT * FROM points WHERE source = 'visit'")
        self.assertAlmostEqual((geo.parse_iso(visit["received_at"]) - geo.parse_iso(visit["recorded_at"])).total_seconds(),
                               6000, delta=5)

    def test_same_tap_sent_twice_is_recorded_once(self):
        first = self.tap("/api/trip/start", 0, "s1").json
        self.assertEqual(self.tap("/api/trip/start", 0, "s1").json, first)
        for _ in range(3):
            self.assertLess(self.tap("/api/visit", 0, "v1", note="Shop").status_code, 300)
        self.tap("/api/visit", 0, "v2", note="Shop")
        end = self.tap("/api/trip/end", 0, "e1").json
        again = self.tap("/api/trip/end", 0, "e1")
        self.assertEqual((again.status_code, again.json), (200, end))
        self.assertEqual(self.tap("/api/trip/start", 0, "s1").json, first)      # a late repeat starts no new day
        self.assertEqual(self.one("SELECT COUNT(*) FROM trips")[0], 1)
        self.assertEqual(self.one("SELECT COUNT(*) FROM points WHERE source = 'visit'")[0], 2)

    def test_ids_of_two_workers_do_not_mix(self):
        self.tap("/api/trip/start", 0, "same")
        self.client("ravi").post("/api/trip/start", data={**POS, "event_id": "same"})
        self.assertEqual(self.one("SELECT COUNT(*) FROM trips")[0], 2)

    def test_refused_tap_can_be_tried_again(self):
        self.assertEqual(self.tap("/api/trip/end", 0, "x").status_code, 404)
        self.assertEqual(self.c.post("/api/trip/start", data={"event_id": "y"}).status_code, 400)
        self.assertEqual(self.tap("/api/trip/start", 0, "y").status_code, 201)
        self.assertEqual(self.tap("/api/trip/end", 0, "x").status_code, 200)

    def test_too_old_and_odd_ages(self):
        self.assertEqual(self.tap("/api/visit", 8 * 24 * 60).status_code, 400)
        self.assertEqual(self.c.post("/api/visit", data={**POS, "age_ms": "inf"}).status_code, 400)
        for odd in ("-5000000", "nan", "x", ""):
            self.assertEqual(self.c.post("/api/visit", data={**POS, "age_ms": odd}).status_code, 201)
        late = self.one("SELECT MAX(ABS(strftime('%s', received_at) - strftime('%s', recorded_at))) FROM points")[0]
        self.assertEqual(late, 0)

    def test_old_end_does_not_close_a_newer_day(self):
        self.tap("/api/trip/start", 10)
        self.assertEqual(self.tap("/api/trip/end", 60).status_code, 404)

    def test_points_that_arrive_before_a_late_start_join_it(self):
        self.c.post("/api/location", json={"points": [self.point(geo.now_local() - timedelta(minutes=20), 18.5)]})
        self.assertIsNone(self.one("SELECT trip_id FROM locations")[0])
        self.tap("/api/trip/start", 30)
        self.assertIsNotNone(self.one("SELECT trip_id FROM locations")[0])

    def test_tracker_opens_without_internet_files(self):
        r = self.client().get("/sw.js")
        self.assertEqual((r.status_code, "javascript" in r.content_type), (200, True))
        for f in [x for x in r.text.split('"') if x.startswith("/static/")]:
            self.assertEqual(self.client().get(f).status_code, 200, f)


class FieldStudyTests(Base):
    def test_verdicts_are_compared_with_the_log(self):
        now = geo.now_local().replace(hour=9, minute=0, second=0) - timedelta(days=1)
        self.make_trip("VAN 1", now, now + timedelta(hours=1))
        self.client("asha").post("/api/location", json={"points": [
            self.point(now + timedelta(seconds=30 * i), 18.5 + i * 0.002) for i in range(100)]})
        day = now.date().isoformat()
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            log = os.path.join(d, "log.csv")
            with open(log, "w", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                w.writerow(field_study.COLUMNS)
                w.writerow(["P1", "VAN 1", day, "honest", "yes", "Phone A", ""])
                w.writerow(["P1", "VAN 1", day, "honest", "no", "Phone A", "plan not followed"])
                w.writerow(["P2", "VAN 2", day, "fake_gps", "yes", "Phone B", ""])
            before = self.one("SELECT COUNT(*) FROM day_cache")[0]
            out = field_study.analyse(log, geo.DB_PATH)
            self.assertEqual(self.one("SELECT COUNT(*) FROM day_cache")[0], before)     # the real data is only read
        self.assertEqual([d["participant"] for d in out["days"]], ["P1"])
        self.assertIn(out["days"][0]["verdict"], ("verified", "unclear", "suspicious"))
        self.assertEqual(len(out["skipped"]), 2)
        self.assertNotIn("18.5", json.dumps(out["days"][0].get("checks")))

    def test_mistakes_in_the_log_are_named(self):
        with tempfile.TemporaryDirectory() as d:
            log = os.path.join(d, "log.csv")
            with open(log, "w") as f:
                f.write(",".join(field_study.COLUMNS) + "\nP1,VAN 1,28-12-2026,honest,yes,,\n")
            with self.assertRaisesRegex(SystemExit, "line 2"):
                field_study.read_log(log)


if __name__ == "__main__":
    unittest.main()
