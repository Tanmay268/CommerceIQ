#!/bin/sh
set -e
# Render/Heroku hand out postgres:// URLs; SQLAlchemy wants the driver spelled out.
fix() { echo "$1" | sed -e 's#^postgres://#postgresql+psycopg2://#' -e 's#^postgresql://#postgresql+psycopg2://#'; }
export DATABASE_URL="$(fix "$DATABASE_URL")"
export AI_DATABASE_URL="${AI_DATABASE_URL:-$DATABASE_URL}"
# First boot: load the cleaned CSVs. Later boots find the data and skip this.
python - <<'PY'
import sys; sys.path.insert(0, "src")
from sqlalchemy import text
from db import get_engine
e = get_engine()
try:
    with e.connect() as c: n = c.execute(text("select count(*) from orders")).scalar()
except Exception:
    n = 0
if n:
    print(f"database already loaded ({n} orders)")
else:
    print("empty database - loading data"); import load_to_db; load_to_db.main()
PY
exec uvicorn api.main:app --host 0.0.0.0 --port "${PORT:-8000}"
