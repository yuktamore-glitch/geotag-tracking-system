"""Read GPS geotags (latitude, longitude, altitude, time) from a photo's EXIF data."""

from datetime import datetime

from PIL import Image

GPS_IFD = 0x8825          # EXIF pointer to the GPS block
EXIF_IFD = 0x8769         # EXIF pointer to the camera/details block
DATETIME_ORIGINAL = 0x9003
DATETIME = 0x0132

# Tag numbers inside the GPS block
GPS_LAT_REF, GPS_LAT = 1, 2
GPS_LON_REF, GPS_LON = 3, 4
GPS_ALT_REF, GPS_ALT = 5, 6


def _to_degrees(dms):
    """Convert (degrees, minutes, seconds) to decimal degrees: 18° 31' 12" -> 18.52."""
    d, m, s = (float(x) for x in dms)
    return d + m / 60.0 + s / 3600.0


def _parse_time(text):
    try:
        return datetime.strptime(str(text).strip("\x00 "), "%Y:%m:%d %H:%M:%S").isoformat()
    except (TypeError, ValueError):
        return None


def read_geotag(path):
    """Return {'lat', 'lon', 'altitude', 'taken_at'} or None if the photo has no GPS tag."""
    with Image.open(path) as img:
        exif = img.getexif()
        gps = exif.get_ifd(GPS_IFD)
        if not gps or GPS_LAT not in gps or GPS_LON not in gps:
            return None

        lat = _to_degrees(gps[GPS_LAT])
        lon = _to_degrees(gps[GPS_LON])
        if str(gps.get(GPS_LAT_REF, "N")).upper().startswith("S"):
            lat = -lat
        if str(gps.get(GPS_LON_REF, "E")).upper().startswith("W"):
            lon = -lon

        altitude = None
        if GPS_ALT in gps:
            altitude = float(gps[GPS_ALT])
            if gps.get(GPS_ALT_REF) in (1, b"\x01"):
                altitude = -altitude

        details = exif.get_ifd(EXIF_IFD)
        taken_at = _parse_time(details.get(DATETIME_ORIGINAL) or exif.get(DATETIME))

    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return {"lat": round(lat, 7), "lon": round(lon, 7), "altitude": altitude, "taken_at": taken_at}
