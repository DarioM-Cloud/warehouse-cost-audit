"""Generate a synthetic warehouse: table storage, dependencies and read history.

The columns follow the shape of a cloud warehouse's usage views (storage per table,
object dependencies and access history), so the same audit can run on a real export.
Every name and number here is invented.
"""

from __future__ import annotations

import csv
import random
from datetime import datetime, timedelta
from pathlib import Path

GB = 1024**3
AS_OF = datetime(2026, 6, 30, 23, 0, 0)

TABLE_FIELDS = ["database_name", "schema_name", "table_name", "table_type", "row_count",
                "active_bytes", "time_travel_bytes", "failsafe_bytes", "created", "last_altered"]
DEPENDENCY_FIELDS = ["referenced_object", "referencing_object"]
ACCESS_FIELDS = ["query_id", "query_start_time", "role_name", "object_name"]

SUBJECTS = ["orders", "customers", "products", "invoices", "payments", "shipments", "events",
            "sessions", "campaigns", "returns", "inventory", "suppliers"]


def _table(db, schema, name, rows, active_gb, retention_gb=0.0, created_days=400,
           altered_days=2, table_type="BASE TABLE"):
    active = int(active_gb * GB)
    retention = int(retention_gb * GB)
    return {
        "database_name": db, "schema_name": schema, "table_name": name, "table_type": table_type,
        "row_count": rows, "active_bytes": active, "time_travel_bytes": retention // 2,
        "failsafe_bytes": retention - retention // 2,
        "created": (AS_OF - timedelta(days=created_days)).date().isoformat(),
        "last_altered": (AS_OF - timedelta(days=altered_days)).isoformat(sep=" "),
    }


def build(seed: int = 7) -> dict[str, list[dict]]:
    rng = random.Random(seed)  # noqa: S311 - reproducible sample data, not security
    tables: list[dict] = []
    deps: list[dict] = []
    reads: list[tuple[str, str, int]] = []  # (object, role, days ago)

    for subject in SUBJECTS:
        raw = f"RAW.LANDING.{subject.upper()}"
        clean = f"ANALYTICS.STAGING.{subject.upper()}_CLEAN"
        daily = f"ANALYTICS.PROD.{subject.upper()}_DAILY"
        size = rng.uniform(5, 120)
        tables.append(_table("RAW", "LANDING", subject.upper(), rng.randint(10**6, 10**8), size,
                             retention_gb=size * rng.uniform(0.1, 0.4)))
        tables.append(_table("ANALYTICS", "STAGING", f"{subject.upper()}_CLEAN",
                             rng.randint(10**6, 10**8), size * 0.6))
        tables.append(_table("ANALYTICS", "PROD", f"{subject.upper()}_DAILY", 0, 0,
                             table_type="VIEW"))
        deps += [{"referenced_object": raw, "referencing_object": clean},
                 {"referenced_object": clean, "referencing_object": daily}]
        # Two thirds of the subjects feed live dashboards; the rest went quiet.
        if rng.random() < 0.67:
            reads += [(daily, "BI_READER", rng.randint(0, 60)) for _ in range(rng.randint(20, 80))]
        else:
            reads += [(daily, "BI_READER", rng.randint(150, 300)) for _ in range(rng.randint(3, 10))]

    # Old development copies that nobody reads: the expensive surprise.
    for i, subject in enumerate(["events", "sessions", "orders"]):
        tables.append(_table("ANALYTICS", "DEV", f"{subject.upper()}_BACKFILL_V{i + 2}",
                             rng.randint(10**8, 10**9), rng.uniform(400, 900),
                             retention_gb=rng.uniform(50, 150), created_days=500,
                             altered_days=rng.randint(200, 420)))
    # A table with heavy time travel / fail-safe storage, read every day.
    tables.append(_table("ANALYTICS", "PROD", "PRICE_HISTORY", 5 * 10**7, 30, retention_gb=95))
    reads += [("ANALYTICS.PROD.PRICE_HISTORY", "ANALYST", d) for d in range(0, 90, 3)]
    # Empty leftovers.
    for name in ["TMP_IMPORT", "TEST_LOAD_2024"]:
        tables.append(_table("ANALYTICS", "SANDBOX", name, 0, 0.001, created_days=300,
                             altered_days=280))

    access = []
    for n, (obj, role, days_ago) in enumerate(sorted(reads)):
        start = AS_OF - timedelta(days=days_ago, minutes=rng.randint(0, 1200))
        access.append({"query_id": f"q{n:06d}", "query_start_time": start.isoformat(sep=" "),
                       "role_name": role, "object_name": obj})
    return {"tables": tables, "dependencies": deps, "access_history": access}


def write(out_dir: Path, seed: int = 7) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    data = build(seed)
    fields = {"tables": TABLE_FIELDS, "dependencies": DEPENDENCY_FIELDS,
              "access_history": ACCESS_FIELDS}
    for name, rows in data.items():
        with (out_dir / f"{name}.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields[name])
            writer.writeheader()
            writer.writerows(rows)
    return out_dir
