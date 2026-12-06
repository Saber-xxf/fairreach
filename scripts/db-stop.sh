#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
conda run -n fairreach pg_ctl -D "$ROOT/.postgres/data" -m fast stop
