"""Automated tests. Run:  python -m unittest

They use a temporary database and photo folder, so your real data is never touched.
"""

import atexit
import io
import os
import re
import sqlite3
import tempfile
import unittest
from datetime import timedelta

_tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
atexit.register(_tmp.cleanup)
os.environ.update(DB_PATH=os.path.join(_tmp.name, "test.db"), UPLOAD_DIR=os.path.join(_tmp.name, "uploads"),
                  ADMIN_PASSWORD="test-admin-pw", SECRET_KEY="test")

import accounts  # noqa: E402
import app as geo  # noqa: E402

PW = "worker-pass"
TABLES = ("locations", "points", "trips", "login_failures", "users")


class Base(unittest.TestCase):
    def setUp(self):
        with geo.db() as conn:
            for t in TABLES:
                conn.execute(f"DELETE FROM {t}")
            accounts.ensure_admin(conn, "test-admin-pw")
            self.asha, _ = accounts.add_user(conn, "asha", "Asha", "worker", "VAN 1", PW)
            self.ravi, _ = accounts.add_user(conn, "ravi", "Ravi", "worker", "VAN 2", PW)
            accounts.add_user(conn, "meena", "Meena", "manager", None, PW)

    def client(self, username=None, password=PW):
        c = geo.app.test_client()
        if username:
            r = self.login(c, username, password)
            self.assertEqual(r.status_code, 302, r.text)
        return c

    def login(self, c, username, password=PW, url="/login"):
        return c.post(url, data={"username": username, "password": password})

    def one(self, sql, *args):
        with geo.db() as conn:
            return conn.execute(sql, args).fetchone()

    def make_trip(self, device, start, end=None, km=0):
        with geo.db() as conn:
            return conn.execute("INSERT INTO trips (device, started_at, ended_at, distance_km) VALUES (?, ?, ?, ?)",
                                (device, geo.iso(start), geo.iso(end), km)).lastrowid

    @staticmethod
    def point(t, lat, lon=73.85):
        return {"lat": lat, "lon": lon, "accuracy": 8, "ts": t.replace(tzinfo=geo.TZ).timestamp() * 1000}


class LoginTests(Base):
    def test_roles_reach_only_their_pages(self):
        #            page      worker  manager  admin
        for page, *expected in [("/track", 200, 302, 302), ("/live", 302, 200, 200), ("/report", 302, 200, 200),
                                ("/staff", 302, 302, 200), ("/password", 200, 200, 200)]:
            for who, code in zip(("asha", "meena", "admin"), expected):
                c = self.client(who, "test-admin-pw" if who == "admin" else PW)
                self.assertEqual(c.get(page).status_code, code, f"{who} {page}")
        self.assertEqual(self.client("asha").get("/api/live").status_code, 403)
        self.assertEqual(self.client("meena").post("/staff").status_code, 302)

    def test_logged_out(self):
        c = self.client()
        self.assertEqual(c.get("/api/live").status_code, 401)
        self.assertIn("/login", c.get("/live").location)

    def test_every_route_needs_a_login_except_the_public_ones(self):
        c = self.client()
        for rule in geo.app.url_map.iter_rules():
            if rule.endpoint in geo.PUBLIC_ENDPOINTS:
                continue
            url = re.sub(r"<[^>]+>", "1", rule.rule)
            method = "GET" if "GET" in rule.methods else next(iter(rule.methods - {"OPTIONS", "HEAD"}))
            r = c.open(url, method=method)
            self.assertTrue(r.status_code == 401 or "/login" in (r.location or ""), f"{method} {url}: {r.status_code}")

    def test_blocked_after_five_wrong_passwords(self):
        c = self.client()
        for _ in range(accounts.MAX_FAILURES):
            self.assertEqual(self.login(c, "asha", "wrong").status_code, 200)
        self.assertEqual(self.login(c, "ASHA").status_code, 429)        # even the right password, any capitals
        self.assertEqual(self.login(c, "ravi").status_code, 302)        # others are not affected
        with geo.db() as conn:
            conn.execute("UPDATE login_failures SET at = at - ?", (accounts.FAILURE_WINDOW_S + 1,))
        self.assertEqual(self.login(c, "asha").status_code, 302)

    def test_login_never_redirects_to_another_site(self):
        for bad in ("//evil.com", "/%5Cevil.com", "https://evil.com"):
            self.assertEqual(self.login(self.client(), "meena", url="/login?next=" + bad).location, "/")
        self.assertEqual(self.login(self.client(), "meena", url="/login?next=/report").location, "/report")

    def test_changing_password_logs_out_other_devices(self):
        here, other = self.client("asha"), self.client("asha")
        r = here.post("/password", data={"old": "wrong", "new": "new-pass-1", "again": "new-pass-1"})
        self.assertIn("current password is wrong", r.text)
        here.post("/password", data={"old": PW, "new": "new-pass-1", "again": "new-pass-1"})
        self.assertEqual(here.get("/track").status_code, 200)
        self.assertIn("/login", other.get("/track").location)
        self.client("asha", "new-pass-1")

    def test_changes_from_another_website_are_refused(self):
        c = self.client("admin", "test-admin-pw")
        r = c.post(f"/staff/{self.asha}/active", headers={"Sec-Fetch-Site": "cross-site"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(self.one("SELECT active FROM users WHERE id = ?", self.asha)[0], 1)

    def test_default_admin_password_is_replaced_by_the_configured_one(self):
        with geo.db() as conn:
            admin = conn.execute("SELECT id FROM users WHERE username = 'admin'").fetchone()["id"]
            accounts.set_password(conn, admin, accounts.DEFAULT_ADMIN_PASSWORD)
            accounts.ensure_admin(conn, "private-password")
        self.client("admin", "private-password")
        with geo.db() as conn:      # a password that isn't the default is never overwritten
            accounts.ensure_admin(conn, "something-else")
        self.client("admin", "private-password")


class StaffTests(Base):
    def setUp(self):
        super().setUp()
        self.admin = self.client("admin", "test-admin-pw")

    def add(self, **data):
        return self.admin.post("/staff", data={"name": "New", "username": "newbie", "role": "worker",
                                               "device": "VAN 9", **data})

    def test_new_worker_can_log_in_with_the_shown_password(self):
        r = self.add()
        password = re.search(r"password <code>(\w+)</code>", r.text).group(1)
        self.assertIn("VAN 9", self.client("newbie", password).get("/track").text)

    def test_bad_input_is_refused(self):
        for data in ({"username": "asha"}, {"username": "a b"}, {"device": "van 1"}, {"device": " "}, {"role": "boss"},
                     {"name": ""}):
            self.assertEqual(self.add(**data).status_code, 400, data)

    def test_switching_off_logs_out_and_closes_the_trip(self):
        worker = self.client("asha")
        self.make_trip("VAN 1", geo.now_local() - timedelta(hours=1))
        self.admin.post(f"/staff/{self.asha}/active")
        self.assertIn("/login", worker.get("/track").location)
        self.assertEqual(self.login(self.client(), "asha").status_code, 200)
        self.assertIsNotNone(self.one("SELECT ended_at FROM trips")[0])
        self.assertEqual(self.add(device="VAN 1").status_code, 200)           # the vehicle is free again
        self.assertEqual(self.admin.post(f"/staff/{self.asha}/active").status_code, 400)   # ...and now taken

    def test_admin_cannot_switch_off_themselves(self):
        me = self.one("SELECT id FROM users WHERE username = 'admin'")[0]
        self.assertEqual(self.admin.post(f"/staff/{me}/active").status_code, 400)

    def test_vehicle_cannot_change_during_a_trip(self):
        self.make_trip("VAN 1", geo.now_local())
        self.assertEqual(self.admin.post(f"/staff/{self.asha}/vehicle", data={"device": "VAN 7"}).status_code, 400)
        self.assertEqual(self.admin.post(f"/staff/{self.ravi}/vehicle", data={"device": "VAN 7"}).status_code, 302)


class TrackingTests(Base):
    def test_full_day(self):
        c = self.client("asha")
        photo = lambda: (io.BytesIO(b"not a real image"), "p.jpg")   # noqa: E731
        pos = {"lat": 18.5, "lon": 73.85}
        self.assertEqual(c.post("/api/trip/start", data={**pos, "photo": photo()}).status_code, 201)
        self.assertEqual(c.post("/api/visit", data={**pos, "note": "Shop"}).status_code, 201)
        self.assertEqual(c.post("/api/location", json={"points": [self.point(geo.now_local(), 18.5)]}).json["saved"], 1)
        self.assertEqual(c.post("/api/trip/end", data={**pos, "photo": photo()}).status_code, 200)
        rep = self.client("meena").get("/api/report?device=VAN 1").json
        self.assertEqual(rep["trips"][0]["recorded_by"], "Asha")
        self.assertEqual([v["source"] for v in rep["visits"]], ["start", "visit", "end"])
        csv = self.client("meena").get("/api/report.csv?device=VAN 1").text
        self.assertIn("Recorded by,Asha", csv)

    def test_worker_cannot_record_as_someone_else(self):
        self.client("asha").post("/api/location", json={"device": "VAN 2", "points": [self.point(geo.now_local(), 18.5)]})
        self.assertEqual(self.one("SELECT device FROM locations")[0], "VAN 1")

    def test_page_left_open_by_another_user_is_refused(self):
        r = self.client("asha").post("/api/location", json={"user_id": str(self.ravi), "points": []})
        self.assertEqual(r.status_code, 409)

    def test_odd_json_does_not_crash(self):
        for body in ([], "x", 5, {"points": "x"}, {"points": [1, None]}):
            self.assertLess(self.client("asha").post("/api/location", json=body).status_code, 500)

    def test_late_points_join_their_own_trip_and_fix_its_km(self):
        now = geo.now_local()
        old = self.make_trip("VAN 1", now - timedelta(hours=5), now - timedelta(hours=3))
        running = self.make_trip("VAN 1", now - timedelta(hours=1))
        t = now - timedelta(hours=4)
        pts = [self.point(t + timedelta(minutes=i), 18.5 + i * 0.005) for i in range(5)]    # ~2.2 km
        pts.append(self.point(now - timedelta(hours=2), 18.6))                              # between the trips
        self.client("asha").post("/api/location", json={"points": pts})
        with geo.db() as conn:
            ids = [r[0] for r in conn.execute("SELECT trip_id FROM locations ORDER BY recorded_at")]
        self.assertEqual(ids, [old] * 5 + [None])
        self.assertAlmostEqual(self.one("SELECT distance_km FROM trips WHERE id = ?", old)[0], 2.22, delta=0.05)
        self.assertIsNone(self.one("SELECT ended_at FROM trips WHERE id = ?", running)[0])

    def test_traccar_uses_the_personal_key(self):
        key = self.one("SELECT traccar_key FROM users WHERE id = ?", self.asha)[0]
        c = self.client()
        for bad in ("", "track123", "x"):
            self.assertEqual(c.get(f"/osmand?key={bad}&id=VAN 1&lat=18.5&lon=73.8").status_code, 403)
        self.assertEqual(c.get(f"/osmand?key={key}&id=VAN 2&lat=99&lon=73.8").status_code, 400)
        self.assertEqual(c.get(f"/osmand?key={key}&id=VAN 2&lat=18.5&lon=73.8").status_code, 200)
        self.assertEqual(self.one("SELECT device FROM locations")[0], "VAN 1")
        self.assertIsNotNone(self.one("SELECT trip_id FROM locations")[0])


class UpgradeTests(unittest.TestCase):
    def test_old_database_is_backed_up_and_repaired(self):
        path, saved = os.path.join(_tmp.name, "old.db"), geo.DB_PATH
        now = geo.now_local()
        old = sqlite3.connect(path)
        old.executescript("""
            CREATE TABLE points (id INTEGER PRIMARY KEY, source TEXT, device TEXT, label TEXT, lat REAL, lon REAL,
                altitude REAL, accuracy REAL, filename TEXT, recorded_at TEXT);
            CREATE TABLE trips (id INTEGER PRIMARY KEY, device TEXT, started_at TEXT, ended_at TEXT, start_lat REAL,
                start_lon REAL, end_lat REAL, end_lon REAL, distance_km REAL, start_photo TEXT, end_photo TEXT);
            CREATE TABLE locations (id INTEGER PRIMARY KEY, device TEXT, trip_id INTEGER, lat REAL, lon REAL,
                accuracy REAL, speed REAL, heading REAL, altitude REAL, battery REAL, recorded_at TEXT, received_at TEXT);
        """)
        old.execute("INSERT INTO trips (id, device, started_at, ended_at, distance_km) VALUES (1, 'V', ?, ?, 0)",
                    (geo.iso(now - timedelta(hours=2)), geo.iso(now)))
        for i in range(3):
            old.execute("INSERT INTO locations (device, lat, lon, recorded_at) VALUES ('V', ?, 73.8, ?)",
                        (18.5 + i * 0.005, geo.iso(now - timedelta(minutes=60 - i))))
        old.commit()
        old.close()
        try:
            geo.DB_PATH = path
            geo.init_db()
            geo.init_db()     # safe to run again
            with geo.db() as conn:
                self.assertAlmostEqual(conn.execute("SELECT distance_km FROM trips").fetchone()[0], 1.11, delta=0.03)
                self.assertEqual(conn.execute("SELECT COUNT(*) FROM users").fetchone()[0], 1)
            backup = sqlite3.connect(path + ".before-accounts")
            self.assertEqual(backup.execute("SELECT distance_km FROM trips").fetchone()[0], 0)
            backup.close()
        finally:
            geo.DB_PATH = saved


if __name__ == "__main__":
    unittest.main()
