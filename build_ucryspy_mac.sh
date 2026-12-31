#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ "$(uname -s)" != Darwin ]; then
    printf '%s\n' 'Use python desktop/build.py on Windows or Linux.' >&2
    exit 1
fi
exec "${PYTHON:-python3}" desktop/build.py "$@"
