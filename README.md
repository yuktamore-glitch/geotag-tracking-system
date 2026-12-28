# 📍 Geotag Tracking System

**Live vehicle tracking for field marketing staff**, built with Python + Flask + SQLite + Leaflet.

A start photo and an end photo alone don't prove that someone actually went on their route. Here, the worker's phone
**sends its GPS position the whole day**, from **Start day** to **End day**. The manager can then see:

- **where every vehicle is right now** on a live map
- a **daily report**: start point, end point, the real route, **km travelled**, every stop, every shop visit
- **proof photos** taken with the phone camera at the start, at each visit and at the end, stamped with the live GPS position
- **warnings** when tracking was switched off for a while, or when a photo looks like an old one being re-used

It also keeps the original feature: **photo geotags**, which reads the GPS position hidden inside any photo and pins it on a map.

| Live map (manager) | Daily report (manager) |
|---|---|
| ![Live map](docs/screenshot_live.jpg) | ![Daily report](docs/screenshot_report.jpg) |

**Dashboard** (all pictures show simulated data)

![Dashboard](docs/screenshot_dashboard.jpg)

| Phone: before starting | Phone: on duty | Report timeline |
|---|---|---|
| ![Tracker off](docs/screenshot_tracker_off.jpg) | ![Tracker on](docs/screenshot_tracker_on.jpg) | ![Timeline](docs/screenshot_report_timeline.jpg) |

---

## 🧭 How a working day looks

```
 Worker's phone (/track)                         Server (Flask + SQLite)                Manager (/live, /report)
 ─────────────────────────                       ───────────────────────                ────────────────────────
 📷 Start day  ── photo + GPS + time ─────────▶  trips row opened, start photo saved
 🚗 driving    ── GPS point every 30 s / 25 m ─▶  locations table  ────────────────────▶  live map, moves every 10 s
 🏪 Log visit  ── note + photo + GPS ─────────▶  points table (visit)                   pin on map + timeline
 (no signal)   ── all saved on the phone,     ─▶  sent later with their original times
                  uploaded when back online
 📷 End day    ── photo + GPS ────────────────▶  trip closed, km calculated  ──────────▶  daily report + CSV for Excel
```

---

## ✨ Features

**Phone tracker** (`/track`, for field staff)
| Feature | Details |
|---|---|
| Start day / End day | Each needs a **camera photo** (the camera opens directly). The phone's live GPS and the time of the tap are stamped on it. |
| Live GPS | Sends a point every **30 s**, or sooner after moving **25 m** (`watchPosition`, high accuracy) |
| Log a visit | Shop or client name + photo + position, shown on the report |
| Works offline | GPS points, **Start day, visits, End day and their photos** are saved on the phone and sent later with their **original times**. The page itself also opens without internet, once it has been opened online after logging in |
| Keeps the screen on | Uses the Screen Wake Lock API so the phone doesn't sleep |
| Battery level | Sent with each point, shown to the manager |
| Survives reload | If the page is closed and opened again, the open trip resumes automatically |

**Manager**
| Page | What it shows |
|---|---|
| Dashboard `/dashboard` | Refreshes itself every 10 s: vehicles on duty, km, visits, clients reached, a trust bar per vehicle, an activity feed with pop-ups, and a 14-day km chart |
| Clients `/clients` | Click the map to add a client with a circle (geofence). Arrive and leave times are then found from GPS automatically |
| Monthly `/monthly` | Km and fuel money per vehicle, split into verified / unclear / suspicious km, with CSV. An admin sets the ₹ per km |
| Live map `/live` | Each vehicle as **Moving / Stopped / Offline**, last update, speed, today's km, battery, today's route. Refreshes every 10 s. |
| Daily report `/report` | Pick a vehicle and a date: km, start → end time, moving / stopped time, average and top speed, start and end photos, a timeline, and a map with start (S), end (E), stops, visits and gaps |
| Warnings | Tracking gaps · photo GPS far from the phone's GPS · bad GPS readings ignored · trip not ended |
| Downloads | **CSV** (opens in Excel: summary, stops with Google Maps links, gaps, visits) and **GPX** route (Google Earth, Strava, QGIS) |
| Photo geotags `/photos` | Upload any photos: the GPS position inside each one is read and pinned |

**A login for every person**, with three roles:

| Role | Phone tracker | Live map, reports, photos | Staff page |
|---|---|---|---|
| Worker | ✅ only their own vehicle | ❌ | ❌ |
| Manager | ❌ | ✅ | ❌ |
| Admin | ❌ | ✅ | ✅ |

The **Staff page** `/staff` adds people, makes new passwords, changes a worker's vehicle and switches accounts off.

---

## 🚀 Run it on your computer

You need **Python 3.10+**.

```powershell
git clone https://github.com/yuktamore-glitch/geotag-tracking-system.git
cd geotag-tracking-system
python -m venv .venv
.venv\Scripts\activate          # on Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
python simulate_day.py          # optional: demo data (one finished day + one vehicle live now)
python app.py
```

Open **http://localhost:5000** and log in as `admin` with the password `admin123`. Then open **Staff** and add your workers.
The default password is only for trying it on your own computer. **Never share the app on the internet with it**: use
`run_private.ps1` (below) instead.

`python simulate_day.py --clear` removes the demo data again.

### 🔐 Run with private passwords: `run_private.ps1`

```powershell
.\run_private.ps1
```

| Step | What the script does |
|---|---|
| 1 | The first time, it creates **`passwords.txt`** with a random 12-character admin password (no look-alikes such as `0/o` or `1/l`) |
| 2 | Reads `ADMIN_PASSWORD=` from that file into an environment variable |
| 3 | Starts `app.py` with **debug mode off** |

- `passwords.txt` is listed in `.gitignore`, so it **never goes to GitHub**.
- It's the **first** password of the user `admin`. After the first start, the password is stored (hashed) in the database, so
  editing the file changes nothing. Change it in the app: click your name in the menu.
- Forgot it? Run `.venv\Scripts\flask.exe reset-password admin`, which prints a new one.
- Debug mode is off by default because Flask's debug error page can run Python code. It must never be reachable
  from the internet. Turn it on only locally, with `$env:FLASK_DEBUG = "1"`.

### Settings (environment variables)

| Variable | Default | Meaning |
|---|---|---|
| `ADMIN_PASSWORD` | `admin123` | first password of the user `admin` |
| `APP_TZ` | `Asia/Kolkata` | time zone used for "today" and report times |
| `SECRET_KEY` | random, saved in `.secret_key` | signs the login cookie |
| `DB_PATH` / `UPLOAD_DIR` | `geotag.db` / `uploads` | where the database and photos are kept |
| `HOST` / `PORT` | `127.0.0.1` / `5000` | where the server listens |

```powershell
$env:ADMIN_PASSWORD = "a-strong-password"; python app.py
```

### 📱 Using it from a real phone: why it needs `https://`

Phone browsers **only share GPS with `https://` sites** (or `localhost`). `http://192.168.x.x:5000` on the same Wi-Fi
**won't work**: the page opens, but location is refused. So the app needs an HTTPS address. There are two free ways:

| | **A. VS Code port forwarding** | **B. PythonAnywhere hosting** |
|---|---|---|
| Cost | Free | Free (Beginner plan) |
| Runs when your computer is off | ❌ no | ✅ yes, 24/7 |
| Address | `https://xxxx-5000.inc1.devtunnels.ms` (can change) | `https://<username>.pythonanywhere.com` (fixed) |
| Database and photos kept | ✅ on your computer | ✅ on PythonAnywhere's disk |
| Setup time | 2 minutes | about 15 minutes, once |
| Best for | testing, small office team | daily use by field staff |

(Render's and Koyeb's free plans were rejected: their disk is wiped on every restart, so trips and photos would disappear.)

### A. 🖥️ Run from VS Code and share with phones (port forwarding)

The repo has a ready VS Code task in [.vscode/tasks.json](.vscode/tasks.json).

1. Open the `geotag-tracking-system` folder in VS Code (**File → Open Folder…**).
2. **Terminal → Run Task… → Run Geotag app**. Click **Allow** if asked.
   The terminal shows `Running on http://127.0.0.1:5000`. Leave it open.
3. Press **Ctrl + J** to open the bottom panel, then the **PORTS** tab → **Forward a Port** → type `5000` → Enter.
   Sign in with GitHub if asked (this only gives VS Code permission to create the tunnel).
4. **Right-click the row → Port Visibility → Public.** The Visibility column must say **🌐 Public**, not 🔒 Private.
5. Copy the **Forwarded Address**:
   - phone: `https://xxxx-5000.inc1.devtunnels.ms/track` (a worker's login)
   - computer: `https://xxxx-5000.inc1.devtunnels.ms/live` (a manager's or admin's login)
6. To stop: the trash-can icon in the task's terminal, then right-click the port → **Stop Forwarding Port**.

How it works: VS Code opens an outgoing, encrypted connection from your computer to Microsoft's
**Dev Tunnels** service. Phones connect to Microsoft's `https://` address, and the traffic is passed down that connection to
`127.0.0.1:5000`. Nothing on your router has to be opened.
**Private** = only you, after a GitHub login. **Public** = anyone with the link, so the app's own logins are the lock.

⚡ Keep the computer awake: **Settings → System → Power → Sleep when plugged in → Never**. While it sleeps, phones
can't upload. Their points wait on the phone (offline queue) and arrive when it wakes, but the live map stops.

### B. ☁️ Host on PythonAnywhere (free, 24/7)

Files used: [deploy/setup_pythonanywhere.sh](deploy/setup_pythonanywhere.sh) and
[deploy/pythonanywhere_wsgi.py](deploy/pythonanywhere_wsgi.py).

1. **Sign up** at pythonanywhere.com → *Pricing & signup* → **Beginner: $0/month** → *Create a Beginner account*.
   - The username becomes your address: `yuktatrack` → `https://yuktatrack.pythonanywhere.com`.
   - Click **Register** **once**, then click the link in the **confirmation email** (check Spam).
   - Many quick attempts trigger *"Rate limit exceeded"*. Wait 15–60 minutes before trying again.
2. **Make the upload zip** on your computer (it contains only files tracked by git, so no database and no passwords):
   ```powershell
   git archive -o geotag-deploy.zip HEAD
   ```
3. **Files** tab → **Upload a file** → choose `geotag-deploy.zip`. It goes to `/home/<username>/`.
4. **Consoles** tab → **Bash**, and run:
   ```bash
   bash <(unzip -p ~/geotag-deploy.zip deploy/setup_pythonanywhere.sh)
   ```
   This unzips to `~/geotag-tracking-system`, creates the virtualenv `~/.virtualenvs/geotag` (Python 3.12) and installs
   `flask`, `pillow` and `tzdata`. Running it again later **updates the code but keeps `geotag.db` and `uploads/`**.
5. **Web** tab → **Add a new web app** → *Next* → **Manual configuration** → **Python 3.12**.
   - **Virtualenv:** `/home/<username>/.virtualenvs/geotag`
   - **WSGI configuration file** (click its link): replace everything with
     [deploy/pythonanywhere_wsgi.py](deploy/pythonanywhere_wsgi.py) and put **your own admin password** where it says `CHANGE-ME`.
     The file refuses to start while a `CHANGE-ME` is left.
   - **Force HTTPS:** enabled.
   - Click the green **Reload** button.
6. Open `https://<username>.pythonanywhere.com/live`.

Free plan details: one web app and 512 MB disk. Phone camera photos are 2–5 MB each, so that's only about 100–250 photos:
delete old ones from `uploads/`, or see *Ideas for later*. A free site **expires after 1 month** (PythonAnywhere's help page,
checked December 2026), so extend it on the **Web** tab before then. It also gets 100 CPU seconds a day. Outgoing internet is limited, but this app doesn't need any.

### 📱 What the field worker does every day

1. Opens `https://<your-site>/track` on the phone and logs in with **their own username and password** (only the first time; it's
   remembered for 30 days). **Add to Home screen** makes it open like an app.
2. Checks the vehicle name shown at the top, taps **Start day**, takes the photo, and taps **Allow** for location.
3. Keeps the page open with the screen on. **Log a visit** at each shop.
4. At the end of the day, taps **End day** and takes the end photo.

### 🔋 Tracking with the screen off: Traccar Client (optional)

A web page **can't** track with the screen locked: Android and iPhone pause it to save battery. For all-day
tracking in a pocket, install the free **Traccar Client** app (Android / iOS) and set:

| Setting | Value |
|---|---|
| Server URL | copy it from the **Staff page** → *Traccar app URL* (every worker has their own key) |
| Device identifier | anything: the key decides whose vehicle it is |
| Frequency | `30` seconds · Location accuracy: **high** |

The app's points arrive at `/osmand` and show on the same live map and reports. The worker can still use
`/track` for the start, visit and end photos.

---

## 🧠 Trust interval: is this day genuine?

Eight checks ([trust.py](trust.py)) each give a belief in *genuine* and in *fake*: speed, natural GPS signal, teleports, impossible gaps,
photo position, visit position, replay of an earlier day, and phone motion. Dempster's rule combines them, and the belief in *genuine* is multiplied
by the share of the day in which the phone was heard.

| Verdict | Meaning |
|---|---|
| ✓ Verified | well covered, and nothing contradicts it. **Not proof:** a skilled cheat can still pass |
| ? Unclear | evidence is missing (no signal, phone off). **Not an accusation** |
| ! Suspicious | evidence contradicts the day. Open the report to see which check failed, and talk to the worker first |

**Phone motion** ([static/motion.js](static/motion.js)): between two GPS points the phone works out how much it shook and how far it turned.
If GPS says "driving" while the phone lies still, or the turns don't match the route, the day is contradicted. Only three small numbers
per point are sent, never raw sensor data. Some browsers need one tap on **Allow motion sensor**. Without the sensor (or with the
Traccar app) the check is simply "unknown". It can't stop someone who refuses the sensor or forges its data.

The accuracy was measured **only in simulation**: `python research/experiment.py`, `research/motion_study.py`, then `research/figures.py` (these need `numpy` and
`matplotlib`). The paper is in [paper/](paper/) and is built by `paper/build_paper.py` (needs `python-docx`).

---

## 🗂️ Project structure

```
geotag-tracking-system/
├── app.py              # Flask server: login, pages, tracker API, live + report API, photo API, SQLite
├── accounts.py         # Users, roles, password hashing, login limits
├── trust.py            # trust interval: eight checks + Dempster's rule
├── research/           # simulation study, results.json, figures and field_study.py (real phones)
├── study/              # field-study kit: plan, consent form draft and log template
├── paper/              # IEEE-style paper (Word, PDF and the script that builds it)
├── tests/              # automated tests (python -m unittest)
├── tracking.py         # Trip maths: clean GPS, distance, stops, gaps, speeds  (no Flask - easy to test)
├── geotag.py           # Reads the GPS geotag from a photo's EXIF data
├── simulate_day.py     # Demo data: a full working day + a vehicle that is live now
├── make_samples.py     # Creates test photos with GPS tags (for the photo page)
├── requirements.txt    # flask, pillow, tzdata
├── run_private.ps1     # run locally with a private admin password from passwords.txt (not in git)
├── .vscode/tasks.json  # VS Code task "Run Geotag app"
├── deploy/
│   ├── setup_pythonanywhere.sh   # install / update on PythonAnywhere (keeps database + photos)
│   └── pythonanywhere_wsgi.py    # WSGI file template (set your admin password)
├── templates/
│   ├── _nav.html       # top menu shared by manager pages
│   ├── dashboard.html, clients.html, monthly.html
│   ├── login.html
│   ├── password.html   # change your own password
│   ├── staff.html      # add and manage people (admin)
│   ├── track.html      # phone tracker
│   ├── live.html       # live map
│   ├── report.html     # daily report
│   └── photos.html     # photo geotags
├── static/
│   ├── track.js        # GPS watch, offline queues, camera, wake lock
│   ├── sw.js           # opens the tracker without internet
│   ├── manifest.json, icon-*.png   # "Add to Home screen"
│   ├── motion.js       # motion-sensor summary (shake and turn) for the trust interval
│   ├── common.js       # map + helpers shared by live and report
│   ├── live.js         # live map refresh every 10 s
│   ├── report.js       # report: numbers, warnings, map, timeline
│   ├── photos.js       # photo geotag page
│   └── style.css
├── docs/               # README images + make_diagrams.py that draws them
├── uploads/            # photos (created at runtime, not in git)
└── geotag.db           # SQLite database (created at runtime, not in git)
```

---

## 🔬 Micro-details: how live tracking works inside

### 1. Getting GPS in the browser

```js
navigator.geolocation.watchPosition(onFix, onError, { enableHighAccuracy: true, maximumAge: 0 })
```

`watchPosition` calls `onFix` every time the phone gets a new position. Each fix has `latitude`, `longitude`,
`accuracy` (radius in metres, so 8 means "within 8 m"), `speed` (m/s), `heading`, `altitude` and a `timestamp`.

Sending every fix would waste battery and data, so the tracker only sends when one of these is true:

```
time since last sent ≥ 30 s     OR     distance from last sent ≥ 25 m
```

Standing still: 2 points a minute. Driving at 40 km/h (11 m/s): about one point every 2–3 s.

### 2. Offline queue

Each point first goes into a **queue saved in `localStorage`** (the phone's storage for this site). Every 15 s,
and as soon as the phone is back online, up to 200 queued points are posted to `/api/location` and removed from
the queue only after the server says OK. Each point carries its own `ts` (phone time), so a point recorded at
10:15 but uploaded at 10:40 is stored as **10:15**. The server refuses times more than 5 minutes in the future or 7 days old.

**Start day, visits and End day** use a second queue in **IndexedDB**, because photos are too big for `localStorage`. Each tap is saved
first and sent second, with two extra fields:

| Field | Why |
|---|---|
| `event_id` | A random id. If the answer gets lost and the phone sends the tap again, the server returns the first answer and records nothing twice. |
| `age_ms` | How long ago the button was tapped. The server subtracts it from its own clock, so a phone with a wrong clock still gets the right time. |

They are sent in order, and GPS points wait until their Start day has arrived. A tap that the server refuses stays on the phone and is
shown with the reason and a **Try again** button. Older than 7 days is refused. In the report, late taps are marked *"sent 42 min later"*,
because their time comes from the phone and not from the server.

[static/sw.js](static/sw.js) (a service worker) keeps a copy of the tracker page, so it opens without internet. Logging out deletes the copy.

### 3. Cleaning bad GPS readings

GPS is noisy, especially indoors and between tall buildings. Before any maths, `tracking.clean()` drops:

| Rule | Why |
|---|---|
| `accuracy > 100 m` | a fix with a huge error circle (indoors, network-only location) |
| speed from the previous kept point `> 180 km/h` | an impossible jump, a glitch (the demo has one jumping 6 km) |
| same time as the previous point | a duplicate |

### 4. Distance without counting GPS jitter

A parked phone's GPS still "moves" a few metres every reading. In the chart below, look at the
**1–5 km/h of fake speed during every stop**. Adding those tiny moves would add kilometres that never happened.

![Day timeline](docs/day_timeline.png)

So distance uses an **anchor point**: a move is counted only once the vehicle is **≥ 15 m** from the last counted
point, and that new point becomes the anchor. Inside a detected stop, nothing is counted.

Each counted leg uses the **haversine formula** (distance on a round Earth, R = 6 371 km):

```
a = sin²(Δlat/2) + cos(lat1) · cos(lat2) · sin²(Δlon/2)
d = 2 · R · asin(√a)
```

![Track and distance](docs/track_distance.png)

### 5. Finding stops

Start at a point and keep adding the next points while they are **within 60 m** of it. If that run of points
lasts **5 minutes or more**, it's a stop, with its average position, start time, end time and duration.
Otherwise move on one point and try again. Red-light waits (under 5 min) aren't counted as stops.

### 6. Tracking gaps (honesty check)

If two consecutive points are **10+ minutes apart**, the phone sent nothing: it was switched off, out of
battery, or the page was closed. The report lists every gap with **how far the vehicle moved during it**, and the map
draws it as a **red dashed straight line**, because the real path is unknown. Gap time is counted as neither
moving nor stopped.

```
total time  =  moving time  +  stopped time  +  gap time
avg speed   =  distance ÷ moving time
```

### 7. Proof photos

The camera input uses `<input type="file" accept="image/*" capture="environment">`, which opens the **back
camera directly** on phones. The photo is uploaded together with the phone's **live GPS position at that moment**,
and the server stamps its own time, so the worker can't change the time.

If the photo **also** has its own EXIF GPS tag (see below), the server measures the distance between the
two positions. More than **500 m** apart means the photo was probably taken somewhere else earlier, so the report
shows a warning. In the demo, the Karve Nagar visit photo is 8.2 km off.

### 8. Live status

| Status | Rule |
|---|---|
| 🟢 Moving | last update within 3 min, and speed > 5 km/h (1.5 m/s) |
| 🟠 Stopped | last update within 3 min, slower than that |
| ⚪ Offline | no update for more than 3 min |
| On duty | a trip is open (Start day tapped, End day not yet) |

### 9. Database

| Table | One row per | Key columns |
|---|---|---|
| `trips` | Start day … End day | `device`, `started_at`, `ended_at` (NULL = still running), start/end lat-lon, `distance_km`, `start_photo`, `end_photo` |
| `locations` | GPS point | `device`, `trip_id`, `lat`, `lon`, `accuracy`, `speed`, `heading`, `battery`, `recorded_at` (phone), `received_at` (server) |
| `points` | photo / visit / check-in | `source` (`start`, `end`, `visit`, `photo`, `checkin`), `label`, `lat`, `lon`, `filename`, `exif_gap_m`, `recorded_at` (tap), `received_at` (server) |
| `sent_events` | tap already recorded (kept 14 days) | `id`, `at`, `response` |
| `users` | person | `username`, `name`, `role`, `password_hash`, `device`, `traccar_key`, `active`, `session_version` |
| `clients` | place to visit | `name`, `lat`, `lon`, `radius_m` |
| `fuel_rates` | vehicle | `device`, `rate` |
| `day_cache` | calculated day (safe to delete) | `kind`, `device`, `day`, `signature`, `result` |
| `login_failures` | wrong password in the last 15 min | `username`, `at` |

`trips`, `locations` and `points` also have `user_id`: the login that recorded the row (empty for rows older than accounts).

**Late points:** a phone that was offline can send points after **End day**. Each point joins the trip that was running at its
`recorded_at` time (± 5 minutes, because phone and server clocks differ), and that trip's `distance_km` is calculated again.

**Upgrading an old database** happens by itself at the first start. A copy is saved first as `geotag.db.before-accounts`.

An index on `locations(device, recorded_at)` keeps "today's points for this vehicle" fast, even with millions of rows.

### 10. API

| Who | Method | URL | Body / params |
|---|---|---|---|
| phone | POST | `/api/trip/start` | form: `lat, lon, accuracy, photo, event_id, age_ms` |
| phone | POST | `/api/location` | JSON: `{points: [{lat, lon, accuracy, speed, heading, altitude, battery, ts, shake, turn_a, turn_b}]}` (max 1000) |
| phone | POST | `/api/visit` | form: `lat, lon, note, photo, event_id, age_ms` |
| phone | POST | `/api/trip/end` | form: `lat, lon, photo, event_id, age_ms` |
| phone | GET | `/api/trip/status` | open trip and today's km |
| Traccar | GET/POST | `/osmand?key=&lat=&lon=&timestamp=&speed=&batt=` | OsmAnd protocol (speed in knots) |
| manager | GET | `/api/dashboard` · `/api/monthly?month=YYYY-MM` · `/api/monthly.csv` | dashboard and monthly numbers |
| manager | GET/POST/DELETE | `/api/clients` | `{name, lat, lon, radius_m}` |
| admin | POST | `/api/rate` | `{device, rate}` |
| manager | GET | `/api/live` | every vehicle's latest position and status |
| manager | GET | `/api/report?device=&date=YYYY-MM-DD` | full day summary |
| manager | GET | `/api/report.csv` · `/api/report.gpx` | downloads |

### 11. Security details

- Passwords are stored only as salted **scrypt** hashes. The login cookie is signed with `SECRET_KEY` and lasts 30 days.
- **5 wrong passwords** for one username block that username for 15 minutes. The limit is per username, not per IP address,
  because behind a tunnel every phone has the same address. The downside: someone who knows a username can block it for a while.
- Changing a password, or switching an account off, logs that person out on every device.
- The vehicle comes from the **login**, not from the phone, so a worker can't record as someone else.
- Every page is closed unless the role allows it. A test checks every address without a login.
- Changes sent by another website's page are refused (CSRF), using the browser's `Sec-Fetch-Site` header.
- Uploaded file names are cleaned with `secure_filename()` and given random names. Every text shown in the pages is HTML-escaped.
- ⚠️ **Privacy:** tracking people's location is sensitive. Tell staff clearly when and why they are tracked
  (only between Start day and End day), and follow your local law and company policy.

---

## 🖼️ Photo geotags: how a photo stores its location

When a phone takes a photo with location on, it writes **EXIF** data into the JPEG. Tag **`0x8825`** points to the GPS block:

![EXIF GPS block](docs/exif_gps_breakdown.png)

| GPS tag | Name | Meaning |
|---|---|---|
| 1 | `GPSLatitudeRef` | `N` or `S` |
| 2 | `GPSLatitude` | degrees, minutes, seconds |
| 3 | `GPSLongitudeRef` | `E` or `W` |
| 4 | `GPSLongitude` | degrees, minutes, seconds |
| 5 | `GPSAltitudeRef` | `0` above sea level, `1` below |
| 6 | `GPSAltitude` | metres |

Degrees-minutes-seconds become one decimal number: `decimal = degrees + minutes/60 + seconds/3600`. `S` or `W` makes it negative.

![DMS to decimal](docs/dms_to_decimal.png)

1 second of latitude ≈ 31 m, and the 7th decimal place ≈ 1 cm. The code is in [geotag.py](geotag.py).
Note: WhatsApp and most social apps **remove** EXIF, so forwarded photos have no geotag.

---

## 🩺 Troubleshooting (problems we really hit, and why)

| What you see | Why it happens | Fix |
|---|---|---|
| Map tiles say **"Access blocked · 403 · not following the tile usage policy"** | OpenStreetMap refuses tile requests that don't say which website asked (the `Referer` header). The VS Code tunnel adds the header `Referrer-Policy: same-origin`, so the browser stopped sending it. | Already fixed: every tile request now sets `referrerPolicy: "strict-origin-when-cross-origin"` ([static/common.js](static/common.js)), and the pages have `<meta name="referrer" …>`. Press **Ctrl + F5** to reload. |
| Phone login says **Wrong username or password**, but it's correct | Phone keyboards capitalise the first letter: `ab3x…` becomes `Ab3x…`. Passwords are case-sensitive. | Already fixed: the box has `autocapitalize="none" autocorrect="off" spellcheck="false"` and a **Show password** tick box. |
| The link opens a **GitHub sign-in** page | The VS Code port is still 🔒 **Private** | Right-click the port → **Port Visibility → Public**. You can check from a PC: `curl -I <link>/login` must give `200`, not `302 … tunnels.api.visualstudio.com/auth`. |
| Phone: **"GPS problem: User denied Geolocation"** | Location permission refused for this site | Chrome → ⋮ → Settings → Site settings → Location → allow the site. Also turn on phone **Location**. |
| Phone: **"Location only works on https://"** | Opened with `http://…` or an IP address | Use the `https://` link (VS Code tunnel or PythonAnywhere). |
| Worker shows **Offline** on the live map | No point for 3+ min: screen locked, page closed, or no internet | Keep the screen on, or use the **Traccar Client** app. Points saved offline arrive later with their real times. |
| Only the demo vehicles on the map | The phone never got past login or **Start day** | Check the terminal log: `POST /login … 200` = wrong password, `302` = logged in. Then look for `POST /api/trip/start`. |
| PythonAnywhere **"Rate limit exceeded"** | Too many sign-up or login tries in a few minutes | Wait 15–60 min and fill the form once. |
| No PythonAnywhere confirmation email | Sign-up didn't finish (often because of the rate limit) | Check Spam, then sign up again after the wait. |
| `ZoneInfoNotFoundError: Asia/Kolkata` on Windows | Windows has no time zone database, and Python needs the `tzdata` package | `pip install -r requirements.txt` (it includes `tzdata`). |

## ✅ Tested on a real phone

Through VS Code port forwarding, a real phone was tested end to end:
- login (this test was done before each worker had their own account)
- **Start day** with a camera photo
- 5 live GPS points in about 2 minutes, accuracy about **±11 m**
- **End day**

The vehicle appeared on the computer's live map within 10 seconds. The daily report, CSV and GPX downloads all worked.

## 🧪 Testing it

**Automated tests** (they use a temporary database, never your real one):

```powershell
python -m unittest
```

**By hand:**

1. `python simulate_day.py`, then `python app.py`, and log in as admin.
2. **Live map**: Priya is moving in Kharadi; Rahul is offline after finishing his day.
3. **Daily report** → Rahul: 17.9 km, 3 stops (40/30/45 min), 2 visits, 1 tracking gap of 12 min, 2 bad readings
   ignored, and a warning that one visit photo is 8.2 km from the phone.
4. **Tracker**: open `/track` in a second browser, log in as a worker (add one on the Staff page) and tap Start day. On a laptop, GPS comes from Wi-Fi and is less accurate.

## 🛠️ Built with

Python · Flask · SQLite · Pillow (EXIF) · Leaflet.js + OpenStreetMap · Browser Geolocation, Wake Lock and camera APIs · Matplotlib (README diagrams)

## 💡 Ideas for later

- Shrink photos on the phone before upload (e.g. 1600 px wide, about 300 KB) so the free 512 MB disk lasts for thousands of photos
- Addresses instead of coordinates (reverse geocoding)
- Run the field study: the kit is ready in [study/](study/README.md)
