#!/bin/sh
set -eu
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
    python3 -m venv .venv
fi
if [ ! -f .venv/.kaauto-installed ] || [ requirements.txt -nt .venv/.kaauto-installed ]; then
    .venv/bin/python -m pip install -r requirements.txt
    touch .venv/.kaauto-installed
fi
exec .venv/bin/python -m kaauto
