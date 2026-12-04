#!/usr/bin/env bash
# Render build: install, collect CSS/JS, update the database. Stops on the first error.
set -o errexit

pip install --upgrade pip
pip install -r requirements.txt
python manage.py collectstatic --no-input
python manage.py migrate --no-input

# Optional demo data for a showcase site (set SEED_DEMO=1 and DEMO_PASSWORD in Render). Skips itself if already there.
if [ "${SEED_DEMO:-0}" = "1" ]; then
  python manage.py seed_demo
fi
