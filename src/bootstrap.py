"""First-boot setup for a deployed database: load the cleaned CSVs, then compute customer segments and risk tiers.

Safe to run on every start. Each step runs only if its result is missing, so a database that was loaded
without segments gets them filled in, and existing data is never reloaded. A database that cannot be
reached raises (load_to_db drops tables, so "cannot tell" must never be treated as "empty").
"""

from sqlalchemy import inspect, text

import churn
import load_to_db
import rfm
from db import get_engine


def is_empty(engine, table: str) -> bool:
    if not inspect(engine).has_table(table):
        return True
    with engine.connect() as c:
        return c.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar() == 0


def main():
    engine = get_engine()
    if is_empty(engine, "orders"):
        print("empty database - loading data")
        load_to_db.main()
    if is_empty(engine, "customer_rfm"):
        rfm.main()
    if is_empty(engine, "customer_risk"):
        churn.main()
    print("database ready")


if __name__ == "__main__":
    main()
