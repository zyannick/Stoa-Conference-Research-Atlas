#!/usr/bin/env zsh
set -euo pipefail
REPO_ROOT="$(cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$REPO_ROOT"
export PYTHONPATH="$REPO_ROOT/src"
if [[ ! -f "$REPO_ROOT/data/atlas.db" ]]; then
  python3 -m conference_atlas build --offline
fi
exec python3 -m conference_atlas serve --open
