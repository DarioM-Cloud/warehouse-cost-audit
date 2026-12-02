"""Load warehouse metadata into DuckDB, run the SQL audit and summarise the result."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from importlib.resources import files
from pathlib import Path

import duckdb

TB = 1024**4
INPUTS = ("tables", "dependencies", "access_history")
REQUIRED_COLUMNS = {
    "tables": {"database_name", "schema_name", "table_name", "table_type", "row_count",
               "active_bytes", "time_travel_bytes", "failsafe_bytes", "created", "last_altered"},
    "dependencies": {"referenced_object", "referencing_object"},
    "access_history": {"query_id", "query_start_time", "role_name", "object_name"},
}


class AuditInputError(ValueError):
    """The input folder is missing a file or a column."""


@dataclass(frozen=True)
class Settings:
    days: int = 90
    price_per_tb_month: float = 23.0
    retention_share: float = 0.5
    min_bytes: int = 1024**3
    as_of: datetime | None = None  # default: the latest query in the access history

    def __post_init__(self) -> None:
        if self.days < 1:
            raise ValueError("days must be at least 1")
        if self.price_per_tb_month < 0:
            raise ValueError("price_per_tb_month cannot be negative")
        if not 0 < self.retention_share < 1:
            raise ValueError("retention_share must be between 0 and 1")


@dataclass
class AuditResult:
    as_of: datetime
    settings: Settings
    objects: list[dict]
    findings: list[dict]
    summary: dict = field(default_factory=dict)


def _rows(cursor: duckdb.DuckDBPyConnection) -> list[dict]:
    names = [d[0] for d in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


def load_inputs(con: duckdb.DuckDBPyConnection, data_dir: Path) -> None:
    for name in INPUTS:
        path = data_dir / f"{name}.csv"
        if not path.is_file():
            raise AuditInputError(f"Missing input file: {path.name}")
        relation = con.read_csv(str(path), header=True)
        missing = REQUIRED_COLUMNS[name] - {c.lower() for c in relation.columns}
        if missing:
            raise AuditInputError(f"{path.name} is missing columns: {', '.join(sorted(missing))}")
        relation.create(name)
    con.execute("""
        CREATE OR REPLACE TABLE tables AS
        SELECT * REPLACE (CAST(created AS TIMESTAMP) AS created,
                          CAST(last_altered AS TIMESTAMP) AS last_altered)
        FROM tables
    """)
    con.execute("""
        CREATE OR REPLACE TABLE access_history AS
        SELECT * REPLACE (CAST(query_start_time AS TIMESTAMP) AS query_start_time)
        FROM access_history
    """)


def run_audit(data_dir: Path, settings: Settings | None = None) -> AuditResult:
    settings = settings or Settings()
    con = duckdb.connect()
    try:
        load_inputs(con, Path(data_dir))
        as_of = settings.as_of or con.execute(
            "SELECT coalesce(max(query_start_time), now()::TIMESTAMP) FROM access_history"
        ).fetchone()[0]
        con.execute(
            "CREATE TABLE settings AS SELECT ?::TIMESTAMP AS as_of, ?::INTEGER AS days, "
            "?::DOUBLE AS retention_share, ?::BIGINT AS min_bytes",
            [as_of, settings.days, settings.retention_share, settings.min_bytes],
        )
        sql_dir = files("whaudit") / "sql"
        for script in ("table_usage.sql", "findings.sql"):
            con.execute((sql_dir / script).read_text(encoding="utf-8"))

        objects = _rows(con.execute("SELECT * FROM table_usage ORDER BY total_bytes DESC, fqn"))
        findings = _rows(con.execute("""
            SELECT * FROM findings
            ORDER BY CASE severity WHEN 'high' THEN 0 WHEN 'medium' THEN 1 ELSE 2 END,
                     saving_bytes DESC, fqn
        """))
        result = AuditResult(as_of=as_of, settings=settings, objects=objects, findings=findings)
        result.summary = summarize(result)
        return result
    finally:
        con.close()


def summarize(result: AuditResult) -> dict:
    """Totals, with every table's saving counted once (its largest finding)."""
    price = result.settings.price_per_tb_month
    total_bytes = sum(o["total_bytes"] for o in result.objects)
    per_table: dict[str, int] = {}
    for f in result.findings:
        per_table[f["fqn"]] = max(per_table.get(f["fqn"], 0), f["saving_bytes"])
    unused_bytes = sum(f["saving_bytes"] for f in result.findings if f["rule"] == "UNUSED")
    saving_bytes = sum(per_table.values())
    return {
        "objects": len(result.objects),
        "tables_flagged": len(per_table),
        "total_tb": round(total_bytes / TB, 3),
        "monthly_cost": round(total_bytes / TB * price, 2),
        "unused_share": round(100 * unused_bytes / total_bytes, 1) if total_bytes else 0.0,
        "saving_tb": round(saving_bytes / TB, 3),
        "annual_saving": round(saving_bytes / TB * price * 12, 2),
        "rules": {r: sum(1 for f in result.findings if f["rule"] == r)
                  for r in ("UNUSED", "STALE_DEV_COPY", "HIGH_RETENTION", "EMPTY_TABLE")},
    }
