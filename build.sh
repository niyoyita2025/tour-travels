#!/usr/bin/env bash
# Render build command: ./build.sh
set -o errexit

pip install -r requirements.txt
python manage.py collectstatic --no-input
# Creates/updates the tables in the PostgreSQL database named by DATABASE_URL.
python manage.py migrate --no-input

# Moving to a new database: when NEW_DATABASE_URL is set, copy everything into it (only while it is empty).
if [ -n "${NEW_DATABASE_URL:-}" ]; then
  python manage.py copy_database_to
fi

# First deploy only: load the starter destinations, tours and FAQs into the empty database.
if ! python manage.py shell -c "import sys; from Tour_travels.models import Destination; sys.exit(0 if Destination.objects.exists() else 1)"; then
  python manage.py seed_demo
fi

# Once: every tour gets hourly start times (08:00-17:00), each taken by the first group that books it.
python manage.py use_hourly_start_times

# Create the admin account from DJANGO_SUPERUSER_USERNAME / _EMAIL / _PASSWORD (skipped if it already exists).
if [ -n "${DJANGO_SUPERUSER_PASSWORD:-}" ]; then
  python manage.py createsuperuser --no-input || echo "Admin account already exists, skipping."
fi
