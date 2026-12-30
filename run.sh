#!/usr/bin/env bash
# Ilk calistirmada sanal ortami ve paketleri otomatik kurar.
set -euo pipefail
cd "$(dirname "$0")"
if [[ ! -f .venv/.kuruldu ]]; then
  python3 -m venv .venv
  .venv/bin/pip install -r requirements.txt
  touch .venv/.kuruldu
fi
exec .venv/bin/python rigid3d_studio.py
