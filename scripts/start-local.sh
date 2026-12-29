#!/bin/sh
set -eu
umask 077
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
if [ ! -x .venv/bin/python ]; then
  python3 -m venv .venv
  .venv/bin/python -m pip install -r requirements.txt
fi
export DJANGO_ENV=development
.venv/bin/python manage.py migrate --noinput
.venv/bin/python manage.py seed_site
.venv/bin/python manage.py setup_roles
exec .venv/bin/python manage.py runserver 127.0.0.1:8000
