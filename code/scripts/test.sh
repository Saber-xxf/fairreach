#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CONDA_ENV="${CONDA_ENV:-fairreach}"
conda run -n "$CONDA_ENV" python -m unittest discover -s "$ROOT/tests" -v
