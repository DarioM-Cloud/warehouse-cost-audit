"""Write the audit as a self-contained HTML report and a CSV of findings."""

from __future__ import annotations

import csv
from html import escape
from pathlib import Path

from .audit import TB, AuditResult

GB = 1024**3
RULE_LABELS = {
    "UNUSED": "Unused",
    "STALE_DEV_COPY": "Stale dev copy",
    "HIGH_RETENTION": "High retention",
    "EMPTY_TABLE": "Empty table",
}
COLOURS = {"high": "#b42318", "medium": "#b54708", "low": "#475467", "ok": "#2e6bb0"}


def _size(nbytes: float) -> str:
    if nbytes >= TB:
        return f"{nbytes / TB:,.2f} TB"
    if nbytes >= GB:
        return f"{nbytes / GB:,.1f} GB"
    return f"{nbytes / 1024**2:,.1f} MB"


def _bar_chart(result: AuditResult, top: int = 12) -> str:
    """Horizontal bars of the largest objects, coloured by their worst finding."""
    rank = {"high": 0, "medium": 1, "low": 2}
    worst: dict[str, str] = {}
    for f in result.findings:
        current = worst.get(f["fqn"])
        if current is None or rank[f["severity"]] < rank[current]:
            worst[f["fqn"]] = f["severity"]
    objects = [o for o in result.objects if o["total_bytes"] > 0][:top]
    if not objects:
        return "<p>No stored data.</p>"
    largest = objects[0]["total_bytes"]
    row_h, label_w, bar_w = 28, 330, 380
    height = row_h * len(objects) + 10
    rows = []
    for i, o in enumerate(objects):
        y = i * row_h + 5
        width = max(2, bar_w * o["total_bytes"] / largest)
        colour = COLOURS[worst.get(o["fqn"], "ok")]
        rows.append(
            f'<text x="{label_w - 8}" y="{y + 17}" text-anchor="end">{escape(o["fqn"])}</text>'
            f'<rect x="{label_w}" y="{y + 4}" width="{width:.1f}" height="18" rx="3" fill="{colour}"/>'
            f'<text x="{label_w + width + 6:.1f}" y="{y + 17}">{_size(o["total_bytes"])}</text>'
        )
    return (
        f'<svg role="img" aria-labelledby="chart-title" viewBox="0 0 {label_w + bar_w + 90} '
        f'{height}" class="chart"><title id="chart-title">Largest objects by storage, coloured '
        f'by their most severe finding</title>{"".join(rows)}</svg>'
    )


def render_html(result: AuditResult) -> str:
    s, settings = result.summary, result.settings
    rows = "".join(
        f"<tr><td><span class='sev sev-{f['severity']}'>{f['severity']}</span></td>"
        f"<td>{RULE_LABELS.get(f['rule'], f['rule'])}</td><td><code>{escape(f['fqn'])}</code></td>"
        f"<td class='num'>{_size(f['saving_bytes'])}</td><td>{escape(f['detail'])}</td></tr>"
        for f in result.findings
    ) or "<tr><td colspan='5'>No findings: the warehouse looks clean.</td></tr>"
    rule_counts = " · ".join(f"{RULE_LABELS[r]}: {n}" for r, n in s["rules"].items())
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Warehouse cost audit</title>
<style>
  :root {{ --text:#1b2430; --muted:#4d5a69; --border:#d6dce4; --bg:#f7f8fa; --card:#fff; }}
  body {{ margin:0; font-family:system-ui,"Segoe UI",Arial,sans-serif; color:var(--text);
         background:var(--bg); line-height:1.5; }}
  main {{ max-width:1100px; margin:0 auto; padding:28px 16px 48px; }}
  h1 {{ margin:0 0 4px; }} .muted {{ color:var(--muted); }}
  .kpis {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(190px,1fr)); gap:12px;
          margin:20px 0; }}
  .kpi {{ background:var(--card); border:1px solid var(--border); border-radius:10px; padding:14px; }}
  .kpi b {{ display:block; font-size:1.6rem; }}
  section {{ background:var(--card); border:1px solid var(--border); border-radius:10px;
            padding:16px; margin-top:16px; overflow-x:auto; }}
  .chart {{ width:100%; min-width:640px; font-size:12px; fill:var(--text); }}
  table {{ border-collapse:collapse; width:100%; min-width:760px; font-size:0.92rem; }}
  th, td {{ text-align:left; padding:8px 10px; border-bottom:1px solid var(--border);
           vertical-align:top; }}
  th {{ color:var(--muted); font-size:0.82rem; }} .num {{ text-align:right; white-space:nowrap; }}
  code {{ font-size:0.85rem; }}
  .sev {{ color:#fff; border-radius:999px; padding:1px 9px; font-size:0.78rem; font-weight:600; }}
  .sev-high {{ background:{COLOURS['high']}; }} .sev-medium {{ background:{COLOURS['medium']}; }}
  .sev-low {{ background:{COLOURS['low']}; }}
  .legend span {{ display:inline-block; margin-right:14px; }}
  .legend i {{ display:inline-block; width:12px; height:12px; border-radius:3px;
              margin-right:5px; vertical-align:-1px; }}
</style>
</head>
<body>
<main>
  <h1>Warehouse cost audit</h1>
  <p class="muted">Snapshot {result.as_of:%Y-%m-%d} · reads counted over the last {settings.days}
  days · storage priced at ${settings.price_per_tb_month:g} per TB per month</p>
  <div class="kpis">
    <div class="kpi"><b>{s['total_tb']:,} TB</b>stored in {s['objects']} objects</div>
    <div class="kpi"><b>{s['unused_share']}%</b>of the storage has no reader</div>
    <div class="kpi"><b>{s['tables_flagged']}</b>objects with findings</div>
    <div class="kpi"><b>${s['annual_saving']:,.0f}</b>possible saving per year</div>
  </div>
  <section aria-labelledby="chart-h">
    <h2 id="chart-h">Largest objects</h2>
    <p class="legend"><span><i style="background:{COLOURS['high']}"></i>High</span>
    <span><i style="background:{COLOURS['medium']}"></i>Medium</span>
    <span><i style="background:{COLOURS['low']}"></i>Low</span>
    <span><i style="background:{COLOURS['ok']}"></i>No finding</span></p>
    {_bar_chart(result)}
  </section>
  <section aria-labelledby="findings-h">
    <h2 id="findings-h">Findings</h2>
    <p class="muted">{rule_counts}. Each object's saving is counted once in the totals.</p>
    <table>
      <thead><tr><th scope="col">Severity</th><th scope="col">Rule</th><th scope="col">Object</th>
      <th scope="col" class="num">Saving</th><th scope="col">Why</th></tr></thead>
      <tbody>{rows}</tbody>
    </table>
  </section>
  <p class="muted">Recommended process: pause or rename first, wait a few weeks, then drop after the
  owner confirms.</p>
</main>
</body>
</html>
"""


def write_outputs(result: AuditResult, out_dir: Path) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    html_path = out_dir / "report.html"
    html_path.write_text(render_html(result), encoding="utf-8")
    csv_path = out_dir / "findings.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["severity", "rule", "fqn", "saving_bytes", "detail"],
                                extrasaction="ignore")
        writer.writeheader()
        writer.writerows(result.findings)
    return html_path, csv_path
