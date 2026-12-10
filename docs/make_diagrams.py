"""Draw the explanation images used in the README (needs matplotlib).

Run from the project folder:  python docs/make_diagrams.py
"""

import math
import os
import sys

import matplotlib.pyplot as plt
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
SAMPLE = os.path.join(os.path.dirname(HERE), "sample_photos", "01_Shaniwar_Wada.jpg")

TAG_NAMES = {0: "GPSVersionID", 1: "GPSLatitudeRef", 2: "GPSLatitude", 3: "GPSLongitudeRef",
             4: "GPSLongitude", 5: "GPSAltitudeRef", 6: "GPSAltitude"}


def exif_breakdown():
    """Image 1: the raw GPS tags inside a photo and how they become decimal degrees."""
    gps = Image.open(SAMPLE).getexif().get_ifd(0x8825)
    rows = []
    for tag in sorted(gps):
        val = gps[tag]
        if isinstance(val, tuple):
            val = "(" + ", ".join(f"{float(v):g}" for v in val) + ")"
        if isinstance(val, bytes):
            val = val[0]
        rows.append([f"0x{tag:04X} ({tag})", TAG_NAMES.get(tag, "?"), str(val)])

    d, m, s = (float(x) for x in gps[2])
    lat = d + m / 60 + s / 3600
    d2, m2, s2 = (float(x) for x in gps[4])
    lon = d2 + m2 / 60 + s2 / 3600

    fig, ax = plt.subplots(figsize=(10, 4.2))
    ax.axis("off")
    ax.set_title("Inside a photo: the EXIF GPS block (tag 0x8825)", fontsize=14, weight="bold", loc="left")
    table = ax.table(cellText=rows, colLabels=["Tag id", "Name", "Raw value stored in the file"],
                     loc="upper center", cellLoc="left", colWidths=[0.2, 0.25, 0.55])
    table.auto_set_font_size(False)
    table.set_fontsize(10.5)
    table.scale(1, 1.6)
    for (r, _), cell in table.get_celld().items():
        cell.set_edgecolor("#d0d7de")
        if r == 0:
            cell.set_facecolor("#1f6feb")
            cell.set_text_props(color="white", weight="bold")
    ax.text(0.0, 0.2,
            f"Latitude  = {d:g} + {m:g}/60 + {s:g}/3600 = {lat:.6f}  (Ref N -> positive)\n"
            f"Longitude = {d2:g} + {m2:g}/60 + {s2:g}/3600 = {lon:.6f}  (Ref E -> positive)\n"
            "South (S) or West (W) makes the number negative.",
            transform=ax.transAxes, fontsize=11, family="monospace", va="top")
    fig.tight_layout()
    fig.savefig(os.path.join(HERE, "exif_gps_breakdown.png"), dpi=130)
    plt.close(fig)


def dms_diagram():
    """Image 2: degrees / minutes / seconds as fractions of one degree."""
    fig, ax = plt.subplots(figsize=(10, 2.8))
    ax.set_xlim(18, 19)
    ax.set_ylim(0, 1)
    ax.set_yticks([])
    ax.set_xticks([18 + i / 6 for i in range(7)])
    ax.set_xticklabels(["18°", "10'", "20'", "30'", "40'", "50'", "19°"])
    lat = 18.519574
    ax.axvline(lat, color="#c92a2a", lw=2)
    ax.axvspan(18, 18 + 31 / 60, color="#1f6feb", alpha=0.15)
    ax.text(18.26, 0.55, "31 minutes = 31/60 of a degree", ha="center", fontsize=10)
    ax.text(lat + 0.01, 0.25, f"18° 31' 10.47\"  =  {lat}", color="#c92a2a", fontsize=10.5, weight="bold")
    ax.set_title("1 degree = 60 minutes, 1 minute = 60 seconds  (1 second of latitude ~ 31 m on the ground)",
                 fontsize=11, loc="left")
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    fig.tight_layout()
    fig.savefig(os.path.join(HERE, "dms_to_decimal.png"), dpi=130)
    plt.close(fig)


def haversine_diagram():
    """Image 3: the photo walk drawn as a track, with each leg's haversine distance."""
    from make_samples import PLACES

    def hav(a, b):
        lat1, lon1, lat2, lon2 = map(math.radians, (a[1], a[2], b[1], b[2]))
        h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
        return 2 * 6371 * math.asin(math.sqrt(h))

    fig, ax = plt.subplots(figsize=(9, 6.5))
    xs = [p[2] for p in PLACES]
    ys = [p[1] for p in PLACES]
    ax.plot(xs, ys, "--", color="#1f6feb", lw=2, zorder=1)
    ax.scatter(xs, ys, s=120, color="#1f6feb", edgecolor="white", lw=2, zorder=2)
    total = 0.0
    for i, p in enumerate(PLACES):
        ax.annotate(f"{i + 1}. {p[0]}\n{p[3][11:16]}", (p[2], p[1]), xytext=(-10, 10) if i == 1 else (10, -4),
                    textcoords="offset points", fontsize=9, ha="right" if i == 1 else "left")
        if i:
            km = hav(PLACES[i - 1], p)
            total += km
            mx, my = (xs[i - 1] + xs[i]) / 2, (ys[i - 1] + ys[i]) / 2
            ax.text(mx, my, f"{km * 1000:.0f} m", fontsize=9, color="#c92a2a", weight="bold",
                    bbox=dict(boxstyle="round", fc="white", ec="#c92a2a"))
    ax.set_title(f"Track: points joined in time order\nTotal distance = sum of legs = {total:.3f} km",
                 fontsize=11, loc="left")
    ax.ticklabel_format(useOffset=False)
    ax.margins(x=0.35, y=0.12)
    ax.set_xlabel("longitude")
    ax.set_ylabel("latitude")
    ax.set_aspect(1 / math.cos(math.radians(18.5)))
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(HERE, "track_distance.png"), dpi=130)
    plt.close(fig)


def day_timeline():
    """Image 4: speed through the demo day, with stops and the tracking gap marked.
    Needs the demo data: run  python simulate_day.py  first."""
    import sqlite3
    from datetime import datetime

    sys.path.insert(0, os.path.dirname(HERE))
    from tracking import clean, summarize

    con = sqlite3.connect(os.path.join(os.path.dirname(HERE), "geotag.db"))
    rows = con.execute("SELECT lat, lon, accuracy, recorded_at FROM locations WHERE device = ? ORDER BY recorded_at",
                       ("MH12 AB 1234 - Rahul",)).fetchall()
    if not rows:
        print("no demo data - skipping day_timeline")
        return
    pts = [{"lat": a, "lon": b, "accuracy": c, "t": datetime.fromisoformat(t)} for a, b, c, t in rows]
    s = summarize(pts)
    kept, _ = clean(pts)
    times, speeds = [], []
    from tracking import haversine_m
    for a, b in zip(kept, kept[1:]):
        dt = (b["t"] - a["t"]).total_seconds()
        if dt < 600:
            times.append(b["t"])
            speeds.append(haversine_m(a["lat"], a["lon"], b["lat"], b["lon"]) / dt * 3.6)

    fig, ax = plt.subplots(figsize=(11, 3.8))
    ax.plot(times, speeds, color="#1f6feb", lw=1, label="speed between fixes")
    for i, st in enumerate(s["stops"]):
        ax.axvspan(st["start"], st["end"], color="#f08c00", alpha=0.25, label="stop (60 m circle, 5+ min)" if i == 0 else None)
        ax.text(st["start"] + (st["end"] - st["start"]) / 2, max(speeds) * 0.92, f"Stop {i + 1}\n{st['duration_s'] // 60} min",
                ha="center", va="top", fontsize=9)
    for i, g in enumerate(s["gaps"]):
        ax.axvspan(g["start"], g["end"], color="#c92a2a", alpha=0.2, hatch="//", label="tracking gap (no data 10+ min)" if i == 0 else None)
    ax.set_ylabel("km/h")
    ax.set_title(f"Rahul's demo day: {s['distance_km']:.1f} km · moving {s['moving_s'] // 60} min · "
                 f"stopped {s['stopped_s'] // 60} min · gap {s['gap_s'] // 60} min", loc="left", fontsize=11)
    import matplotlib.dates as mdates
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%H:%M"))
    ax.legend(loc="upper right", fontsize=8, bbox_to_anchor=(1, 0.72))
    ax.grid(alpha=0.3)
    fig.tight_layout()
    fig.savefig(os.path.join(HERE, "day_timeline.png"), dpi=130)
    plt.close(fig)


if __name__ == "__main__":
    day_timeline()
    exif_breakdown()
    dms_diagram()
    haversine_diagram()
    print("diagrams written to", HERE)
