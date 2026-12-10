# PythonAnywhere WSGI file for the Geotag Tracking System.
# Copy ALL of this into the WSGI file linked on the PythonAnywhere "Web" tab,
# then replace the two CHANGE-ME passwords with your own and click "Reload".

import os
import sys

PROJECT = os.path.expanduser("~/geotag-tracking-system")
sys.path.insert(0, PROJECT)

os.environ["ADMIN_PASSWORD"] = "CHANGE-ME-admin"     # manager login: sees everything
os.environ["TRACKER_KEY"] = "CHANGE-ME-tracker"      # field staff login (and Traccar app key)
os.environ["APP_TZ"] = "Asia/Kolkata"

if "CHANGE-ME" in os.environ["ADMIN_PASSWORD"] + os.environ["TRACKER_KEY"]:
    raise RuntimeError("Set your own ADMIN_PASSWORD and TRACKER_KEY in the WSGI file, then reload.")

from app import app as application  # noqa: E402
