#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DATA="$ROOT/.postgres/data"
if [[ ! -f "$DATA/PG_VERSION" ]]; then
  conda run -n fairreach initdb -D "$DATA" --auth=trust -U feng
fi
if ! conda run -n fairreach pg_ctl -D "$DATA" status >/dev/null 2>&1; then
  conda run -n fairreach pg_ctl -D "$DATA" -l "$ROOT/.postgres/postgres.log" -o "-h 127.0.0.1 -p 5432" start
fi
EXISTS="$(conda run -n fairreach psql -h 127.0.0.1 -U feng -d postgres -tAc "SELECT 1 FROM pg_database WHERE datname = 'fairreach'")"
if [[ "$EXISTS" != "1" ]]; then
  conda run -n fairreach createdb -h 127.0.0.1 -U feng fairreach
fi
printf '%s\n' 'PostgreSQL ready: postgresql://feng@127.0.0.1:5432/fairreach'
