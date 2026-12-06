#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONDA_ENV="${CONDA_ENV:-fairreach}"
exec conda run -n "$CONDA_ENV" python "$ROOT/app.py" "$@"
