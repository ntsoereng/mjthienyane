#!/bin/sh
# Run daily under the application's environment and service account.
set -eu
umask 077
cd "$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)"
PYTHON_BIN="${FIRM_PYTHON:-python}"
"$PYTHON_BIN" manage.py purge_expired
"$PYTHON_BIN" manage.py clearsessions
