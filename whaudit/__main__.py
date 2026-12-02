"""Command line: python -m whaudit generate | audit"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

from .audit import AuditInputError, Settings, run_audit
from .generate import write
from .report import write_outputs


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="whaudit", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    gen = sub.add_parser("generate", help="create a synthetic sample warehouse")
    gen.add_argument("--out", type=Path, default=Path("data/sample"))
    gen.add_argument("--seed", type=int, default=7)

    aud = sub.add_parser("audit", help="audit a folder with tables, dependencies and access_history CSVs")
    aud.add_argument("--data", type=Path, default=Path("data/sample"))
    aud.add_argument("--out", type=Path, default=Path("report"))
    aud.add_argument("--days", type=int, default=90, help="read window in days (default 90)")
    aud.add_argument("--price-per-tb", type=float, default=23.0, help="storage price per TB-month")
    aud.add_argument("--as-of", type=datetime.fromisoformat, default=None,
                     help="snapshot date, ISO format (default: latest read in the data)")

    args = parser.parse_args(argv)
    if args.command == "generate":
        print(f"Sample data written to {write(args.out, args.seed)}")
        return 0

    try:
        settings = Settings(days=args.days, price_per_tb_month=args.price_per_tb, as_of=args.as_of)
        result = run_audit(args.data, settings)
    except (AuditInputError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    html_path, csv_path = write_outputs(result, args.out)
    s = result.summary
    print(f"{s['total_tb']} TB in {s['objects']} objects · {s['unused_share']}% unused · "
          f"{s['tables_flagged']} flagged · ~${s['annual_saving']:,.0f}/year")
    print(f"Report: {html_path}\nFindings: {csv_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
