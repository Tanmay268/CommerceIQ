#!/bin/sh
set -e
# Render/Heroku hand out postgres:// URLs; SQLAlchemy wants the driver spelled out.
fix() { echo "$1" | sed -e 's#^postgres://#postgresql+psycopg2://#' -e 's#^postgresql://#postgresql+psycopg2://#'; }
export DATABASE_URL="$(fix "$DATABASE_URL")"
export AI_DATABASE_URL="${AI_DATABASE_URL:-$DATABASE_URL}"
# First boot: load the cleaned CSVs and compute segments / risk tiers. Later boots skip what already exists.
python src/bootstrap.py
exec uvicorn api.main:app --host 0.0.0.0 --port "${PORT:-8000}"
