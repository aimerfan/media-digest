#!/usr/bin/env bash
# Skill-side launcher. SKILL.md invokes every pipeline script through this so
# the repo-root .venv is the runtime, with zero reliance on a persisted shell
# state: PATH is rebuilt deterministically from this script's own location on
# every call. Prepending .venv/Scripts means child processes the scripts spawn
# (yt-dlp) resolve from the venv too, without activating it.
#
# Usage (from repo root, via the Bash tool):
#   bash scripts/run.sh <script_name_without_.py> [args...]
# Manual debugging is documented separately in SETUP.md (activate, then run).

set -euo pipefail

HERE="$(cd "$(dirname "$0")/.." && pwd)"
PY="$HERE/.venv/Scripts/python.exe"

if [ "$#" -lt 1 ]; then
  echo "run.sh: missing script name (e.g. bash scripts/run.sh preflight)" >&2
  exit 1
fi
if [ ! -x "$PY" ]; then
  echo "run.sh: venv interpreter not found at $PY" >&2
  echo "run.sh: create it first -> py -m venv .venv  (see SETUP.md)" >&2
  exit 1
fi

export PATH="$HERE/.venv/Scripts:$PATH"
exec "$PY" "$HERE/scripts/$1.py" "${@:2}"
