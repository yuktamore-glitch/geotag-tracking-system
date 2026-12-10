# 📍 Geotag Tracking System

A small web app, built with **Python + Flask + SQLite + Leaflet**, that tracks locations in two ways:

1. **Photo geotags:** upload photos and the app reads the GPS position hidden inside each one (its EXIF *geotag*) and pins it on a map.
2. **Live check-ins:** your browser shares its current location (or you click the map), and the app saves it for a device or person.

Points for each device are joined in time order to make a **track**, and the app works out the **distance travelled** along it.

![Map with photo pins and tracks](docs/screenshot_map.jpg)

---

## ✨ Features

| Feature | What it does |
|---|---|
| Photo upload (many at once) | Reads latitude, longitude, altitude and time from each photo's EXIF data |
| Skips bad files | Photos with no GPS tag and non-image files are rejected with a reason |
| Live check-in | Uses the browser's Geolocation API (`navigator.geolocation`) |
| Auto tracking | Tick **Auto every 30 s** to log a point every 30 seconds |
| Manual points | Click anywhere on the map to add a point |
| Multiple devices | Each point belongs to a device or person, and each device gets its own colour |
| Tracks + distance | Dashed path per device, total km computed with the haversine formula |
| Filter | Show one device or all of them |
| Photo popups | Click a pin or list item to see the photo, coordinates, altitude and time |
| Export | Download all points as **GeoJSON**, which opens in Google Earth, QGIS or geojson.io |
| Delete | Remove a point (its photo file is deleted too) |

![Clicking a photo opens its popup](docs/screenshot_photo_popup.jpg)

---

## 🚀 How to run it

You need **Python 3.10+**.

```powershell
git clone https://github.com/yuktamore-glitch/geotag-tracking-system.git
cd geotag-tracking-system
python -m venv .venv
.venv\Scripts\activate          # on Mac/Linux: source .venv/bin/activate
pip install -r requirements.txt
python make_samples.py          # optional: makes 4 test photos in sample_photos/
python app.py
```

Then open **http://localhost:5000** in your browser.

> **Tip:** the browser only shares your location on `localhost` or an `https://` site. To check in from your phone, the app must be served over HTTPS.

---

## 🗂️ Project structure

```
geotag-tracking-system/
├── app.py              # Flask server: pages, API, SQLite database
├── geotag.py           # Reads the GPS geotag from a photo's EXIF data
├── make_samples.py     # Creates test photos with GPS tags (a walk around Pune)
├── requirements.txt    # flask, pillow
├── templates/
│   └── index.html      # The page: side panel + map
├── static/
│   ├── app.js          # Map, markers, tracks, upload and check-in logic
│   └── style.css       # Layout and styling (works on phones too)
├── docs/               # README images + make_diagrams.py that draws them
├── uploads/            # Uploaded photos (created at runtime, not in git)
└── geotag.db           # SQLite database (created at runtime, not in git)
```

---

## 🔬 Micro-details: how it works inside

### 1. What is a geotag?

When a phone takes a photo with location turned on, it writes extra information into the JPEG file called **EXIF** (*Exchangeable Image File Format*). EXIF is a list of numbered **tags**. Tag **`0x8825`** points to a separate **GPS block**, which has its own numbered tags:

![EXIF GPS block](docs/exif_gps_breakdown.png)

| GPS tag | Name | Meaning |
|---|---|---|
| 1 | `GPSLatitudeRef` | `N` (north) or `S` (south) |
| 2 | `GPSLatitude` | three numbers: degrees, minutes, seconds |
| 3 | `GPSLongitudeRef` | `E` (east) or `W` (west) |
| 4 | `GPSLongitude` | degrees, minutes, seconds |
| 5 | `GPSAltitudeRef` | `0` = above sea level, `1` = below |
| 6 | `GPSAltitude` | height in metres |

The time comes from EXIF tag `0x9003` (`DateTimeOriginal`, the moment the photo was taken), stored as text like `2026:12:10 09:00:00`.

### 2. Degrees-minutes-seconds → decimal degrees

GPS values are stored as **degrees, minutes, seconds (DMS)**, but maps need one decimal number:

```
decimal = degrees + minutes / 60 + seconds / 3600
```

![DMS to decimal](docs/dms_to_decimal.png)

Example from the sample photo of Shaniwar Wada:

- Latitude `(18, 31, 10.4664)` → 18 + 0.516667 + 0.002907 = **18.519574**
- Longitude `(73, 51, 19.0332)` → **73.855287**
- `S` or `W` makes the number **negative**. For example, Rio de Janeiro is −22.9, −43.2.

Useful scale: **1 second of latitude ≈ 31 m**, and the 7th decimal place ≈ 1 cm. That's why the app rounds to 7 decimals.

This is done by `_to_degrees()` and `read_geotag()` in [geotag.py](geotag.py).

### 3. Distance between two points: the haversine formula

The Earth is round, so we can't use plain Pythagoras on latitude and longitude. The **haversine formula** gives the distance along the Earth's surface:

```
a = sin²(Δlat/2) + cos(lat1) · cos(lat2) · sin²(Δlon/2)
d = 2 · R · asin(√a)          R = 6371 km (Earth's mean radius)
```

All angles must be in **radians** first. A device's **track** is its points sorted by time, and its total distance is the sum of every leg:

![Track and distance](docs/track_distance.png)

For the sample walk: 362 m + 299 m + 642 m = **1.303 km**, the same as the app shows. See `haversine_km()` and `/api/stats` in [app.py](app.py).

### 4. Live location in the browser

`navigator.geolocation.getCurrentPosition()` asks the user for permission, then returns `latitude`, `longitude` and `accuracy` (radius in metres). On a phone this comes from GPS; on a laptop it's usually estimated from Wi-Fi, so it can be off by tens of metres. `enableHighAccuracy: true` asks for the best available fix.

### 5. The database

One SQLite table, `points`:

| Column | Type | Meaning |
|---|---|---|
| `id` | INTEGER | auto number |
| `source` | TEXT | `photo` or `checkin` |
| `device` | TEXT | who or what is tracked (default `default`) |
| `label` | TEXT | photo file name or check-in note |
| `lat`, `lon` | REAL | decimal degrees |
| `altitude` | REAL | metres (photos only) |
| `accuracy` | REAL | metres (check-ins only) |
| `filename` | TEXT | stored photo in `uploads/` |
| `recorded_at` | TEXT | ISO time: photo time, or check-in time |

### 6. The API

| Method | URL | Body | Returns |
|---|---|---|---|
| GET | `/api/points?device=x` | – | all points, oldest first |
| POST | `/api/upload` | form-data: `photos` (files), `device` | `{saved: [...], skipped: [...]}` |
| POST | `/api/checkin` | JSON `{lat, lon, device, label, accuracy}` | `{id}` (201) |
| DELETE | `/api/points/<id>` | – | 204 |
| GET | `/api/stats` | – | points and km per device |
| GET | `/api/export.geojson` | – | GeoJSON FeatureCollection |

Try it from a terminal:

```powershell
curl.exe -H "Content-Type: application/json" -d '{\"lat\":18.5308,\"lon\":73.8475,\"device\":\"bike-01\"}' http://localhost:5000/api/checkin
```

> GeoJSON writes coordinates as **[longitude, latitude]**, the opposite order to most maps. Mixing them up is the most common geotag bug.

### 7. Safety details in the code

- `secure_filename()` cleans uploaded names, and a random prefix stops files overwriting each other.
- A photo without GPS is deleted straight away rather than kept.
- Latitude must be −90…90 and longitude −180…180, or the API returns `400`.
- Upload size is limited to 50 MB per request.
- In the page, every label is HTML-escaped before display, so a note like `<script>` can't run.

---

## 🧪 Testing it

1. `python make_samples.py` → 4 photos appear in `sample_photos/`.
2. Upload all 4 with device `walk-pune` → 4 blue pins and a dashed path, **1.30 km**.
3. Upload a screenshot (no GPS) → it's skipped with *"no GPS geotag in this photo"*.
4. Click **Check in here** → allow location → a new pin at your position.

> ⚠️ **Privacy note:** your own photos' geotags can reveal where you live. Social media sites usually strip EXIF, but files sent as documents keep it.

## 🛠️ Built with

Python · Flask · Pillow (EXIF reading) · SQLite · Leaflet.js · OpenStreetMap tiles · Matplotlib (README diagrams)

## 💡 Ideas for later

- Reverse geocoding: turn coordinates into an address
- Geofences: alert when a device leaves an area
- Heatmap of where photos were taken
- Login so each user only sees their own devices
