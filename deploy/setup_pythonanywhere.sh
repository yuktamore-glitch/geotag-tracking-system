#!/bin/bash
# Run in a PythonAnywhere Bash console, after uploading geotag-deploy.zip to your home folder:
#     bash <(unzip -p ~/geotag-deploy.zip deploy/setup_pythonanywhere.sh)
# Safe to run again for updates: your database (geotag.db) and photos (uploads/) are kept.
set -e
cd ~
mkdir -p geotag-tracking-system
unzip -o -q geotag-deploy.zip -d geotag-tracking-system
cd geotag-tracking-system
mkdir -p uploads
if [ ! -d ~/.virtualenvs/geotag ]; then
  python3.12 -m venv ~/.virtualenvs/geotag
fi
~/.virtualenvs/geotag/bin/pip install -q -r requirements.txt
~/.virtualenvs/geotag/bin/python -c "import app; print('App OK. Database:', app.DB_PATH)"
echo
echo "Done. Virtualenv for the Web tab:  $HOME/.virtualenvs/geotag"
