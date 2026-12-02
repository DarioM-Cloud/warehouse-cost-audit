from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path

import pytest

from whaudit.__main__ import main
from whaudit.audit import AuditInputError, Settings, run_audit
from whaudit.generate import ACCESS_FIELDS, DEPENDENCY_FIELDS, TABLE_FIELDS
from whaudit.report import render_html

GB = 1024**3
AS_OF = datetime(2026, 6, 30)


def table(fqn: str, gb: float, *, rows=100, retention_gb=0.0, kind="BASE TABLE",
          altered="2026-06-01 00:00:00"):
    db, schema, name = fqn.split(".")
    return {"database_name": db, "schema_name": schema, "table_name": name, "table_type": kind,
            "row_count": rows, "active_bytes": int(gb * GB), "time_travel_bytes": int(retention_gb * GB),
            "failsafe_bytes": 0, "created": "2025-01-01", "last_altered": altered}


def read(obj: str, when: str, n: int = 0):
    return {"query_id": f"q{n}", "query_start_time": when, "role_name": "READER", "object_name": obj}


def write_csvs(folder: Path, tables, deps, reads) -> Path:
    for name, fields, rows in (("tables", TABLE_FIELDS, tables),
                               ("dependencies", DEPENDENCY_FIELDS, deps),
                               ("access_history", ACCESS_FIELDS, reads)):
        with (folder / f"{name}.csv").open("w", newline="", encoding="utf-8") as handle:
            writer = csv.DictWriter(handle, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
    return folder


@pytest.fixture
def warehouse(tmp_path: Path) -> Path:
    tables = [
        table("RAW.L.EVENTS", 100),                 # feeds a view that is read: used
        table("DB.S.EVENTS_CLEAN", 50),
        table("DB.P.EVENTS_DAILY", 0, rows=0, kind="VIEW"),
        table("RAW.L.LOGS", 200),                   # feeds a view read only long ago: unused
        table("DB.P.LOGS_DAILY", 0, rows=0, kind="VIEW"),
        table("DB.DEV.BIG_COPY", 400, altered="2025-01-01 00:00:00"),  # unused + stale dev
        table("DB.P.PRICES", 10, retention_gb=30),  # read, but mostly retention
        table("DB.SANDBOX.EMPTY", 0.001, rows=0, altered="2025-01-01 00:00:00"),
    ]
    deps = [
        {"referenced_object": "RAW.L.EVENTS", "referencing_object": "DB.S.EVENTS_CLEAN"},
        {"referenced_object": "DB.S.EVENTS_CLEAN", "referencing_object": "DB.P.EVENTS_DAILY"},
        {"referenced_object": "RAW.L.LOGS", "referencing_object": "DB.P.LOGS_DAILY"},
    ]
    reads = [
        read("DB.P.EVENTS_DAILY", "2026-06-20 10:00:00", 1),
        read("DB.P.LOGS_DAILY", "2025-09-01 10:00:00", 2),
        read("DB.P.PRICES", "2026-06-29 10:00:00", 3),
    ]
    return write_csvs(tmp_path, tables, deps, reads)


def rules_by_object(result) -> dict[str, set[str]]:
    out: dict[str, set[str]] = {}
    for f in result.findings:
        out.setdefault(f["fqn"], set()).add(f["rule"])
    return out


def test_transitive_reads_keep_upstream_tables_alive(warehouse):
    found = rules_by_object(run_audit(warehouse, Settings(as_of=AS_OF)))
    assert "RAW.L.EVENTS" not in found
    assert "DB.S.EVENTS_CLEAN" not in found
    usage = {o["fqn"]: o for o in run_audit(warehouse, Settings(as_of=AS_OF)).objects}
    assert usage["RAW.L.EVENTS"]["direct_reads"] == 0
    assert usage["RAW.L.EVENTS"]["downstream_reads"] == 1


def test_old_reads_do_not_count_but_are_reported(warehouse):
    result = run_audit(warehouse, Settings(as_of=AS_OF))
    assert "UNUSED" in rules_by_object(result)["RAW.L.LOGS"]
    detail = next(f["detail"] for f in result.findings if f["fqn"] == "RAW.L.LOGS")
    assert "last read: 2025-09-01" in detail


def test_a_longer_window_changes_the_answer(warehouse):
    found = rules_by_object(run_audit(warehouse, Settings(days=365, as_of=AS_OF)))
    assert "RAW.L.LOGS" not in found


def test_each_rule(warehouse):
    found = rules_by_object(run_audit(warehouse, Settings(as_of=AS_OF)))
    assert found["DB.DEV.BIG_COPY"] == {"UNUSED", "STALE_DEV_COPY"}
    assert found["DB.P.PRICES"] == {"HIGH_RETENTION"}
    assert {"EMPTY_TABLE", "STALE_DEV_COPY", "UNUSED"} <= found["DB.SANDBOX.EMPTY"]


def test_summary_counts_each_table_once(warehouse):
    s = run_audit(warehouse, Settings(as_of=AS_OF, price_per_tb_month=1024)).summary
    # BIG_COPY (400) + LOGS (200) + PRICES retention (30) + EMPTY (~0) GB, at $1 per GB-month
    assert s["annual_saving"] == pytest.approx((400 + 200 + 30 + 0.001) * 12, rel=1e-3)
    assert s["unused_share"] == pytest.approx(100 * 600.001 / 790.001, abs=0.1)
    assert s["rules"]["UNUSED"] == 4  # LOGS, LOGS_DAILY, BIG_COPY and EMPTY


def test_as_of_defaults_to_latest_read(warehouse):
    assert run_audit(warehouse).as_of == datetime(2026, 6, 29, 10, 0)


def test_missing_file_and_column(tmp_path):
    with pytest.raises(AuditInputError, match="tables.csv"):
        run_audit(tmp_path)
    write_csvs(tmp_path, [table("A.B.C", 1)], [], [])
    bad = (tmp_path / "tables.csv").read_text().replace("row_count", "rows")
    (tmp_path / "tables.csv").write_text(bad)
    with pytest.raises(AuditInputError, match="row_count"):
        run_audit(tmp_path)


@pytest.mark.parametrize("kwargs", [{"days": 0}, {"price_per_tb_month": -1},
                                    {"retention_share": 1.5}])
def test_settings_are_validated(kwargs):
    with pytest.raises(ValueError):
        Settings(**kwargs)


def test_report_escapes_names(tmp_path):
    write_csvs(tmp_path, [table("A.B.<script>", 1)], [], [])
    html = render_html(run_audit(tmp_path, Settings(as_of=AS_OF)))
    assert "<script>" not in html and "&lt;script&gt;" in html


def test_cli_end_to_end(tmp_path, capsys):
    data, out = tmp_path / "data", tmp_path / "out"
    assert main(["generate", "--out", str(data)]) == 0
    assert main(["audit", "--data", str(data), "--out", str(out)]) == 0
    assert (out / "report.html").is_file() and (out / "findings.csv").is_file()
    assert "unused" in capsys.readouterr().out


def test_cli_reports_bad_input(tmp_path, capsys):
    assert main(["audit", "--data", str(tmp_path)]) == 2
    assert "Missing input file" in capsys.readouterr().err
