"""Tests for the trust interval, clients, dashboard and monthly report."""

import random
import unittest
from datetime import datetime, timedelta

import trust
from tests.test_app import Base, geo
from tracking import geofence_visits

T0 = datetime(2026, 1, 5, 9)


def drive(minutes=120, seed=1, t0=T0, noise=0.00003):
    """A real-looking drive north at about 8 m/s, one point every 15 s."""
    rng = random.Random(seed)
    lat, out = 18.5, []
    for i in range(minutes * 4):
        v = rng.uniform(6, 10)
        lat += v * 15 / 111_195
        out.append({"lat": lat + rng.gauss(0, noise), "lon": 73.85 + rng.gauss(0, noise), "t": t0 + timedelta(seconds=15 * i),
                    "accuracy": round(rng.uniform(4, 15), 1), "speed": v})
    return out


def proof(p, exif=20):
    return {"lat": p["lat"], "lon": p["lon"], "t": p["t"], "exif_gap_m": exif}


class TrustTests(unittest.TestCase):
    def test_combine(self):
        self.assertEqual(trust.combine([]), (0.0, 0.0))
        g, f = trust.combine([(0.5, 0), (0.5, 0)])
        self.assertAlmostEqual(g, 0.75)
        a = trust.combine([(0.3, 0), (0, 0.8), (0.2, 0)])
        b = trust.combine([(0.2, 0), (0.3, 0), (0, 0.8)])
        self.assertAlmostEqual(a[0], b[0])                # the order doesn't matter
        self.assertLessEqual(sum(a), 1)

    def test_honest_day_is_verified(self):
        pts = drive()
        t = trust.assess(pts, [proof(pts[100])])
        self.assertEqual(t["verdict"], "verified", t)

    def test_silence_is_unclear_never_suspicious(self):
        pts = drive()
        t = trust.assess(pts[:100] + pts[-100:], [proof(pts[50])])
        self.assertEqual(t["verdict"], "unclear", t)
        self.assertEqual(trust.assess([])["verdict"], "unclear")
        self.assertEqual((trust.assess([])["low"], trust.assess([])["high"]), (0, 1))

    def test_break_between_two_trips_is_not_silence(self):
        pts = drive()
        a, b = pts[:200], pts[280:]
        t = trust.assess(a + b, trips=[(a[0]["t"], a[-1]["t"]), (b[0]["t"], b[-1]["t"])])
        self.assertEqual(t["coverage"], 1.0)

    def test_attacks_are_suspicious(self):
        pts = drive()
        self.assertEqual(trust.assess(pts, [proof(pts[100], exif=6000)])["verdict"], "suspicious")
        far = {**pts[100], "lat": 18.1}
        self.assertEqual(trust.assess(pts, [proof(far, exif=None)])["verdict"], "suspicious")
        self.assertEqual(trust.assess(pts, [proof(far, exif=20)])["verdict"], "unclear")    # the photo supports it: conflict
        self.assertEqual(trust.assess(pts, history={trust.cell(p) for p in pts})["verdict"], "suspicious")
        self.assertEqual(trust.assess([{**p, "accuracy": 5.0, "speed": 0.0} for p in pts])["verdict"], "suspicious")
        jump = [{**p, "lat": p["lat"] + (0.2 if 100 <= i < 200 else 0)} for i, p in enumerate(pts)]
        self.assertEqual(trust.assess(jump)["verdict"], "suspicious")

    def test_same_road_on_another_day_is_fine(self):
        old = {trust.cell(p) for p in drive(seed=2)}
        self.assertEqual(trust.assess(drive(), history=old)["verdict"], "verified")

    def test_single_glitch_is_forgiven(self):
        pts = drive()
        pts[100] = {**pts[100], "lat": pts[100]["lat"] + 0.05}
        self.assertNotEqual(trust.assess(pts)["verdict"], "suspicious")

    def test_geofence(self):
        c = {"name": "Shop", "lat": 18.5, "lon": 73.85, "radius_m": 150}
        at = lambda m, lat: {"lat": lat, "lon": 73.85, "t": T0 + timedelta(minutes=m)}   # noqa: E731
        inside = [at(m, 18.5) for m in (10, 12, 14)]
        v = geofence_visits([at(0, 18.6)] + inside + [at(15, 18.503)] + [at(17, 18.5)] + [at(30, 18.6), at(40, 18.5)], c)
        self.assertEqual([(x["arrive"].minute, x["leave"].minute) for x in v], [(10, 17)])


class SiteTests(Base):
    def setUp(self):
        super().setUp()
        with geo.db() as conn:
            for t in ("clients", "fuel_rates", "day_cache"):
                conn.execute(f"DELETE FROM {t}")
        self.admin, self.boss = self.client("admin", "test-admin-pw"), self.client("meena")
        self.day = geo.now_local().replace(hour=0, minute=0, second=0) - timedelta(days=1) + timedelta(hours=9)
        self.pts = drive(60, t0=self.day)
        self.make_trip("VAN 1", self.pts[0]["t"], self.pts[-1]["t"])
        with geo.db() as conn:
            for p in self.pts:
                conn.execute("INSERT INTO locations (device, lat, lon, accuracy, speed, recorded_at, received_at) VALUES ('VAN 1',?,?,?,?,?,?)",
                             (p["lat"], p["lon"], p["accuracy"], p["speed"], geo.iso(p["t"]), geo.iso(p["t"])))

    def add_client(self, **data):
        p = self.pts[120]
        return self.boss.post("/api/clients", json={"name": "Shop", "lat": p["lat"], "lon": p["lon"], "radius_m": 1000, **data})

    def report(self):
        return self.boss.get(f"/api/report?device=VAN 1&date={self.day.date()}").json

    def test_client_visit_shows_in_report_and_list(self):
        self.assertEqual(self.report()["client_visits"], [])
        self.assertEqual(self.add_client().status_code, 201)
        self.assertEqual([v["client"] for v in self.report()["client_visits"]], ["Shop"])   # cache noticed the new client
        rows = self.boss.get("/api/clients").json
        self.assertEqual(rows[0]["last"]["device"], "VAN 1")
        self.boss.delete(f"/api/clients/{rows[0]['id']}")
        self.assertEqual(self.report()["client_visits"], [])

    def test_bad_clients_are_refused(self):
        self.add_client()
        self.assertEqual(self.add_client(name="SHOP").status_code, 409)
        for bad in ({"name": ""}, {"lat": 99}, {"radius_m": 5}, {"radius_m": "x"}):
            self.assertEqual(self.add_client(**bad).status_code, 400, bad)

    def test_monthly_km_split_and_money(self):
        url = f"/api/monthly?month={self.day:%Y-%m}"
        v = self.boss.get(url).json[0]
        self.assertAlmostEqual(v["km"], v["verified"] + v["unclear"] + v["suspicious"], places=1)
        self.assertGreater(v["km"], 20)
        self.assertIsNone(v["amount"])
        self.assertEqual(self.boss.post("/api/rate", json={"device": "VAN 1", "rate": 5}).status_code, 403)
        self.assertEqual(self.admin.post("/api/rate", json={"device": "VAN 1", "rate": -1}).status_code, 400)
        self.assertEqual(self.admin.post("/api/rate", json={"device": "VAN 1", "rate": 5}).status_code, 204)
        self.assertAlmostEqual(self.boss.get(url).json[0]["amount"], v["km"] * 5, places=1)
        self.assertEqual(self.boss.get("/api/monthly?month=x").status_code, 400)
        self.assertIn("VAN 1", self.boss.get(url.replace("monthly?", "monthly.csv?")).text)

    def test_cache_follows_new_points(self):
        before = self.report()["summary"]["distance_km"]
        with geo.db() as conn:
            conn.execute("INSERT INTO locations (device, lat, lon, recorded_at, received_at) VALUES ('VAN 1', ?, 73.85, ?, '')",
                         (self.pts[-1]["lat"] + 0.01, geo.iso(self.pts[-1]["t"] + timedelta(minutes=5))))
        self.assertGreater(self.report()["summary"]["distance_km"], before + 1)

    def test_dashboard(self):
        c = self.client("asha")
        c.post("/api/trip/start", data={"lat": 18.5, "lon": 73.85})
        c.post("/api/visit", data={"lat": 18.5, "lon": 73.85, "note": "=cmd"})
        c.post("/api/location", json={"points": [self.point(geo.now_local(), 18.5)]})
        d = self.boss.get("/api/dashboard").json
        self.assertEqual((len(d["days"]), d["visits"], d["vehicles"][0]["trust"]["verdict"]), (14, 1, "unclear"))
        self.assertGreater(d["days"][-2]["km"], 20)
        self.assertEqual(c.get("/api/dashboard").status_code, 403)
        for page in ("/dashboard", "/clients", "/monthly"):
            self.assertEqual(self.boss.get(page).status_code, 200)

    def test_csv_cells_cannot_be_formulas(self):
        self.assertEqual(geo.csv_text("=1+1"), "'=1+1")
        self.assertEqual(geo.csv_text("Shop"), "Shop")


if __name__ == "__main__":
    unittest.main()
