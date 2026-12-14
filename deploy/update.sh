#!/bin/bash
# Pull the latest code from GitHub and restart. Data (db.sqlite3) is kept.
set -e
cd /opt/bbf
sqlite3 db.sqlite3 ".backup backups/db-before-update-$(date +%F-%H%M).sqlite3"
git pull --ff-only
.venv/bin/pip install -q -r requirements.txt
.venv/bin/python manage.py migrate --noinput
.venv/bin/python manage.py collectstatic --noinput -v0
sudo systemctl restart bbf
echo "Updated to: $(git log -1 --format='%h %s')"
