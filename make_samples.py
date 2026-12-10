"""Create a few test photos with GPS geotags, so you can try the app without your own photos.

Run:  python make_samples.py      -> writes JPEGs into sample_photos/
"""

import os
from fractions import Fraction

from PIL import Image, ImageDraw

OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sample_photos")

# A short walk around Pune (name, lat, lon, time)
PLACES = [
    ("Shaniwar Wada", 18.519574, 73.855287, "2026:12:10 09:00:00"),
    ("Dagdusheth Ganpati", 18.516408, 73.856096, "2026:12:10 09:20:00"),
    ("Tulshibaug", 18.513940, 73.854977, "2026:12:10 09:45:00"),
    ("Kasba Ganpati", 18.519126, 73.857660, "2026:12:10 10:10:00"),
]


def to_dms(value):
    value = abs(value)
    d = int(value)
    m = int((value - d) * 60)
    s = round((value - d - m / 60) * 3600, 4)
    return (Fraction(d), Fraction(m), Fraction(s).limit_denominator(10000))


def make_photo(name, lat, lon, when, index):
    img = Image.new("RGB", (640, 420), (40 + index * 40, 110, 170 - index * 25))
    draw = ImageDraw.Draw(img)
    draw.text((20, 20), f"{name}\n{lat:.5f}, {lon:.5f}\n{when}", fill="white")

    exif = img.getexif()
    exif[0x0132] = when                       # DateTime
    exif.get_ifd(0x8769)[0x9003] = when       # DateTimeOriginal
    gps = exif.get_ifd(0x8825)
    gps[1] = "N" if lat >= 0 else "S"
    gps[2] = to_dms(lat)
    gps[3] = "E" if lon >= 0 else "W"
    gps[4] = to_dms(lon)
    gps[5] = 0
    gps[6] = Fraction(560)                    # altitude in metres

    path = os.path.join(OUT, f"{index + 1:02d}_{name.replace(' ', '_')}.jpg")
    img.save(path, exif=exif)
    return path


if __name__ == "__main__":
    os.makedirs(OUT, exist_ok=True)
    for i, (name, lat, lon, when) in enumerate(PLACES):
        print("wrote", make_photo(name, lat, lon, when, i))
