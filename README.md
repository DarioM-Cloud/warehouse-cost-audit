# Warehouse Cost Audit

[![CI](https://github.com/dariom-cloud/warehouse-cost-audit/actions/workflows/ci.yml/badge.svg)](https://github.com/dariom-cloud/warehouse-cost-audit/actions/workflows/ci.yml)
![Python](https://img.shields.io/badge/python-3.10%20%7C%203.11%20%7C%203.12-blue)
![DuckDB](https://img.shields.io/badge/SQL-DuckDB-yellow)
![License](https://img.shields.io/badge/license-MIT-green)

Find the tables in a data warehouse that **cost money and nobody uses**. The audit reads three
metadata exports (storage per table, object dependencies and read history), runs the analysis in
**SQL on DuckDB** and writes an HTML report with the possible yearly saving.

![Example report on the synthetic sample warehouse](docs/report.png)

## Why

Cloud warehouses bill storage every month, and tables pile up: backfills, development copies,
pipelines nobody reads any more. Deleting by gut feeling is risky, because a raw table may look
idle while it feeds a dashboard through two views. This tool answers *what can we safely clean up,
and how much would it save?* with evidence.

## What it checks

| Rule | Severity | Logic |
|---|---|---|
| `UNUSED` | high | No direct read **and** no read of anything built on it (at any depth) in the last N days |
| `STALE_DEV_COPY` | medium | Table in a `DEV`, `TEST`, `SANDBOX`, `TMP` or `SCRATCH` schema not changed in N days |
| `HIGH_RETENTION` | medium | More than half of the storage is time travel or fail-safe (lower the retention period) |
| `EMPTY_TABLE` | low | Base table with no rows |

The key query is a **recursive CTE** that walks the dependency graph, so a table is "used" when any
object downstream of it is read ([`table_usage.sql`](whaudit/sql/table_usage.sql)).

## Quick start

```bash
git clone https://github.com/dariom-cloud/warehouse-cost-audit.git
cd warehouse-cost-audit
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev]"

whaudit audit --data data/sample --out report      # open report/report.html
pytest -q
```

Options: `--days 180` (read window), `--price-per-tb 23` (storage price per TB-month),
`--as-of 2026-06-30` (snapshot date). `whaudit generate --seed 42` creates a new synthetic warehouse.

## Use it on a real warehouse

Export three CSV files with these columns (most warehouses expose them in their usage or
information-schema views) and point `--data` at the folder:

| File | Columns |
|---|---|
| `tables.csv` | `database_name, schema_name, table_name, table_type, row_count, active_bytes, time_travel_bytes, failsafe_bytes, created, last_altered` |
| `dependencies.csv` | `referenced_object, referencing_object` (fully qualified names) |
| `access_history.csv` | `query_id, query_start_time, role_name, object_name` |

Missing files or columns stop the run with a clear message.

## Design decisions

| Decision | Reason |
|---|---|
| SQL in `.sql` files, run by DuckDB | The logic is readable and portable to any SQL warehouse; DuckDB runs it locally for free |
| Settings in a one-row `settings` table | User values are passed as query parameters, never pasted into SQL |
| Usage measured downstream | Avoids the classic mistake of dropping a raw table that feeds a live dashboard |
| Every table's saving counted once | A table can break several rules; the totals do not double count |
| Report is one static HTML file | Easy to attach to a ticket or email, no server needed |
| Synthetic data with a fixed seed | Reproducible results; no real company data anywhere |

## Recommended clean-up process

Pause or rename first, wait a few weeks for complaints, then drop after the owner confirms. The
report gives the evidence; the decision stays with the people who own the data.

## Project structure

```
whaudit/sql/         table_usage.sql (recursive lineage) and findings.sql (rules)
whaudit/audit.py     loads the CSVs into DuckDB, runs the SQL, builds the summary
whaudit/report.py    HTML report with an inline SVG chart, and findings.csv
whaudit/generate.py  synthetic warehouse generator
data/sample/         generated sample (42 objects, ~3.5 TB)
tests/               pytest suite with small hand-made warehouses
```

## License

MIT. Independent personal project, not affiliated with any employer. All data is synthetic.
