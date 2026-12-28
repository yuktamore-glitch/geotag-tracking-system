# PythonAnywhere WSGI file for the Geotag Tracking System.
# Copy ALL of this into the WSGI file linked on the PythonAnywhere "Web" tab,
# then replace the CHANGE-ME password with your own and click "Reload".

import os
import sys

PROJECT = os.path.expanduser("~/geotag-tracking-system")
sys.path.insert(0, PROJECT)

os.environ["ADMIN_PASSWORD"] = "CHANGE-ME-admin"     # first password of the user "admin"
os.environ["APP_TZ"] = "Asia/Kolkata"

if "CHANGE-ME" in os.environ["ADMIN_PASSWORD"]:
    raise RuntimeError("Set your own ADMIN_PASSWORD in the WSGI file, then reload.")

from app import app as application  # noqa: E402
