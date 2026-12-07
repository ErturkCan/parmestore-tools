"""Build a self-contained HTML report from the pipeline database.

    python -m dashboard.build

Runs the pipeline on synthetic sample data first if the database does not
exist yet. Charts are embedded as base64 PNG, so the report has no external
files or network requests.
"""

import argparse
import base64
import csv
import html
import io
import json
import logging
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.pyplot as plt  # noqa: E402

from pipeline.quality import run_checks  # noqa: E402
from pipeline.run import DB_NAME  # noqa: E402
from pipeline.run import run as run_pipeline  # noqa: E402

log = logging.getLogger(__name__)

# Fixed colour per marketplace so a series keeps its colour in every chart.
COLORS = {"bol": "#257de0", "amazon_de": "#f47230"}
LABELS = {"bol": "bol.com", "amazon_de": "Amazon.de"}
SINGLE = "#257de0"
THRESHOLD = "#666666"
TEXT, MUTED, GRID = "#191919", "#666666", "#e6e6e6"

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 9,
    "text.color": TEXT,
    "axes.labelcolor": MUTED,
    "axes.edgecolor": "#bbbbbb",
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.grid": True,
    "axes.grid.axis": "y",
    "grid.color": GRID,
    "grid.linewidth": 0.8,
    "axes.axisbelow": True,
    "xtick.color": MUTED,
    "ytick.color": MUTED,
    "legend.frameon": False,
})


def _png(fig) -> str:
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=120, bbox_inches="tight", metadata={"Software": None})
    plt.close(fig)
    return base64.b64encode(buf.getvalue()).decode("ascii")


def _eur(x) -> str:
    return f"-€{-x:,.2f}" if x < 0 else f"€{x:,.2f}"


def _query(conn, sql, params=()):
    cur = conn.execute(sql, params)
    cols = [d[0] for d in cur.description]
    return [dict(zip(cols, row, strict=True)) for row in cur.fetchall()]


def chart_monthly_margin(conn) -> str:
    rows = _query(conn, "SELECT order_month, marketplace, net_margin_eur FROM margin_by_month")
    months = sorted({r["order_month"] for r in rows})
    markets = [m for m in COLORS if any(r["marketplace"] == m for r in rows)]
    values = {(r["order_month"], r["marketplace"]): r["net_margin_eur"] for r in rows}
    width = 0.8 / max(len(markets), 1)
    fig, ax = plt.subplots(figsize=(10.5, 3.2))
    for i, m in enumerate(markets):
        xs = [k + (i - (len(markets) - 1) / 2) * width for k in range(len(months))]
        ax.bar(xs, [values.get((mo, m), 0) for mo in months], width=width * 0.92,
               color=COLORS[m], label=LABELS[m])
    ax.set_xticks(range(len(months)), [m[2:] for m in months], rotation=0)
    ax.set_ylabel("Net margin (EUR)")
    ax.axhline(0, color="#bbbbbb", linewidth=0.8)
    ax.legend(loc="upper left", ncols=len(markets))
    ax.set_title("Net margin per month by marketplace", loc="left", fontsize=10, color=TEXT)
    return _png(fig)


def chart_category_margin(conn) -> str:
    rows = _query(conn, "SELECT category, margin_pct FROM margin_by_category ORDER BY margin_pct")
    fig, ax = plt.subplots(figsize=(4.6, 3.0))
    names = [r["category"].replace("_", " ") for r in rows]
    vals = [r["margin_pct"] for r in rows]
    bars = ax.barh(names, vals, color=SINGLE, height=0.6)
    ax.bar_label(bars, labels=[f"{v:.1f}%" for v in vals], padding=3, color=TEXT, fontsize=8)
    ax.grid(axis="y", visible=False)
    ax.grid(axis="x", visible=True)
    ax.set_xlabel("Net margin as % of gross revenue")
    ax.set_xlim(min(0, min(vals, default=0) * 1.2), max(vals, default=1) * 1.2)
    ax.set_title("Margin by category", loc="left", fontsize=10, color=TEXT)
    return _png(fig)


def chart_margin_distribution(conn) -> str:
    vals = [r[0] for r in conn.execute("SELECT margin_pct FROM order_margin")]
    fig, ax = plt.subplots(figsize=(4.6, 3.0))
    ax.hist(vals, bins=30, color=SINGLE, edgecolor="white", linewidth=0.6)
    ax.axvline(0, color=THRESHOLD, linewidth=1, linestyle="--")
    ax.set_xlabel("Margin per order (% of sale price)")
    ax.set_ylabel("Orders")
    ax.set_title("Distribution of order margins", loc="left", fontsize=10, color=TEXT)
    return _png(fig)


def chart_alert_prices(conn, limit: int = 4) -> str | None:
    alerts = _query(conn, "SELECT a.sku, a.title, a.alert_threshold_eur, s.url FROM price_alerts a"
                          " JOIN price_summary s USING (listing_id) ORDER BY a.below_threshold_eur DESC LIMIT ?",
                    (limit,))
    if not alerts:
        return None
    fig, axes = plt.subplots(1, len(alerts), figsize=(2.9 * len(alerts), 2.4), squeeze=False)
    for ax, a in zip(axes[0], alerts, strict=True):
        series = conn.execute("SELECT fetched_at, price FROM price_history WHERE url = ? AND price IS NOT NULL"
                              " ORDER BY fetched_at", (a["url"],)).fetchall()
        days = [datetime.fromisoformat(d) for d, _ in series]
        ax.plot(days, [p for _, p in series], color=SINGLE, linewidth=1.6, drawstyle="steps-post")
        ax.axhline(a["alert_threshold_eur"], color=THRESHOLD, linewidth=1, linestyle="--")
        ax.set_title(a["sku"], loc="left", fontsize=9, color=TEXT)
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%b"))
        ax.xaxis.set_major_locator(mdates.MonthLocator(bymonth=(1, 4, 7, 10)))
        ax.set_ylabel("Price (EUR)" if ax is axes[0][0] else "")
    fig.suptitle("Price history for listings with an active alert (dashed line: alert threshold)",
                 x=0.01, ha="left", fontsize=10)
    fig.tight_layout()
    return _png(fig)


def _table(rows: list[dict], columns: list[tuple[str, str]], fmt: dict | None = None) -> str:
    fmt = fmt or {}
    if not rows:
        return '<p class="muted">None.</p>'
    numeric = {k for k, _ in columns if isinstance(rows[0][k], (int, float)) and not isinstance(rows[0][k], bool)}
    head = "".join(
        ('<th class="num">' if key in numeric else "<th>") + html.escape(label) + "</th>" for key, label in columns
    )
    body = []
    for row in rows:
        cells = []
        for key, _ in columns:
            value = row[key]
            text = fmt[key](value) if key in fmt else str(value)
            cls = ' class="num"' if isinstance(value, (int, float)) and not isinstance(value, bool) else ""
            cells.append(f"<td{cls}>{html.escape(text)}</td>")
        body.append("<tr>" + "".join(cells) + "</tr>")
    return f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(body)}</tbody></table>"


def _read_rejects(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return [{"table": r["table"], "line": int(r["line"]), "reason": r["reason"]} for r in csv.DictReader(f)]


CSS = """
body { font: 14px/1.45 -apple-system, "Segoe UI", Helvetica, Arial, sans-serif; color: #191919;
       background: #fafafa; margin: 0; }
main { max-width: 1120px; margin: 0 auto; padding: 24px 28px 48px; }
h1 { font-size: 22px; margin: 0 0 4px; }
h2 { font-size: 16px; margin: 32px 0 10px; }
.muted { color: #666; }
.banner { border: 1px solid #e0b000; background: #fff8dc; padding: 10px 14px; border-radius: 6px; margin: 14px 0 18px; }
.kpis { display: grid; grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); gap: 10px; }
.kpi { background: #fff; border: 1px solid #e6e6e6; border-radius: 6px; padding: 10px 12px; }
.kpi .label { color: #666; font-size: 12px; }
.kpi .value { font-size: 20px; font-variant-numeric: tabular-nums; }
.charts { display: grid; grid-template-columns: 1fr; gap: 12px; }
.row2 { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
figure { margin: 0; background: #fff; border: 1px solid #e6e6e6; border-radius: 6px; padding: 8px; }
figure img { width: 100%; height: auto; display: block; }
table { border-collapse: collapse; background: #fff; font-size: 13px; width: 100%; }
th, td { border-bottom: 1px solid #eee; padding: 5px 8px; text-align: left; }
th { color: #666; font-weight: 600; }
td.num, th.num { text-align: right; font-variant-numeric: tabular-nums; }
.pass { color: #008a17; } .fail { color: #c62828; font-weight: 600; }
.tables { display: grid; grid-template-columns: 1fr 1fr; gap: 16px; }
footer { margin-top: 36px; color: #666; font-size: 12px; }
"""


def build_report(db_path, out_path) -> Path:
    db_path, out_path = Path(db_path), Path(out_path)
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    summary_path = db_path.parent / "run_summary.json"
    summary = json.loads(summary_path.read_text()) if summary_path.exists() else {}

    if summary.get("synthetic"):
        banner = (
            f"<strong>Synthetic sample data.</strong> Every number on this page was produced by "
            f"<code>pipeline.generate</code> (seed {html.escape(str(summary.get('seed')))}) and the illustrative fee "
            "tables in <code>margin/fee_tables.py</code>. None of it is a ParmeStore figure."
        )
    else:
        banner = "<strong>Data source:</strong> CSV files that are not marked as synthetic sample data."

    totals = _query(conn, "SELECT COUNT(*) AS orders, SUM(quantity) AS units, SUM(gross_revenue_eur) AS gross,"
                          " SUM(net_margin_eur) AS net FROM order_margin")[0]
    n_listings = conn.execute("SELECT COUNT(*) FROM listings").fetchone()[0]
    n_alerts = conn.execute("SELECT COUNT(*) FROM price_alerts").fetchone()[0]
    period = conn.execute("SELECT MIN(order_date), MAX(order_date) FROM order_margin").fetchone()
    checks = run_checks(conn)
    n_passed = sum(c.passed for c in checks)
    rejects = _read_rejects(db_path.parent / "rejects.csv")
    margin_pct = 100 * totals["net"] / totals["gross"] if totals["gross"] else 0.0

    kpis = [
        ("Orders", f"{totals['orders']:,}"),
        ("Units", f"{totals['units']:,}"),
        ("Gross revenue (incl. VAT)", _eur(totals["gross"] or 0)),
        ("Net margin", _eur(totals["net"] or 0)),
        ("Net margin / gross", f"{margin_pct:.1f}%"),
        ("Listings", f"{n_listings:,}"),
        ("Active price alerts", f"{n_alerts:,}"),
        ("Rows rejected", f"{len(rejects):,}"),
        ("Quality checks passed", f"{n_passed} / {len(checks)}"),
    ]
    kpi_html = "".join(
        f'<div class="kpi"><div class="label">{html.escape(k)}</div><div class="value">{html.escape(v)}</div></div>'
        for k, v in kpis
    )

    alert_chart = chart_alert_prices(conn)
    charts = [
        f'<figure><img alt="Net margin per month by marketplace" src="data:image/png;base64,'
        f'{chart_monthly_margin(conn)}"></figure>',
        '<div class="row2">'
        f'<figure><img alt="Margin by category" src="data:image/png;base64,{chart_category_margin(conn)}"></figure>'
        f'<figure><img alt="Distribution of order margins" src="data:image/png;base64,'
        f'{chart_margin_distribution(conn)}"></figure></div>',
    ]
    if alert_chart:
        charts.append(f'<figure><img alt="Price history for listings with an active alert" '
                      f'src="data:image/png;base64,{alert_chart}"></figure>')

    money = {k: _eur for k in ("gross_revenue_eur", "net_margin_eur", "latest_price_eur", "alert_threshold_eur",
                               "below_threshold_eur")}
    pct = {"margin_pct": lambda v: f"{v:.1f}%"}
    listing_cols = [("sku", "SKU"), ("marketplace", "Marketplace"), ("category", "Category"), ("units", "Units"),
                    ("gross_revenue_eur", "Gross"), ("net_margin_eur", "Net margin"), ("margin_pct", "Margin")]
    top = _query(conn, "SELECT * FROM margin_by_listing ORDER BY net_margin_eur DESC, listing_id LIMIT 5")
    bottom = _query(conn, "SELECT * FROM margin_by_listing ORDER BY net_margin_eur ASC, listing_id LIMIT 5")
    categories = _query(conn, "SELECT * FROM margin_by_category")
    alerts = _query(conn, "SELECT * FROM price_alerts")
    check_rows = [{"status": "pass" if c.passed else "FAIL", "kind": c.kind, "name": c.name, "value": c.value,
                   "expected": c.expectation} for c in checks]
    checks_html = _table(check_rows, [("status", "Status"), ("kind", "Type"), ("name", "Check"),
                                      ("value", "Value"), ("expected", "Expected")])
    checks_html = checks_html.replace("<td>pass</td>", '<td class="pass">pass</td>').replace(
        "<td>FAIL</td>", '<td class="fail">FAIL</td>')

    generated = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>ParmeStore tools: sample-data report</title>
<style>{CSS}</style>
</head>
<body>
<main>
<h1>ParmeStore tools: sample-data report</h1>
<div class="muted">Orders from {html.escape(str(period[0]))} to {html.escape(str(period[1]))}.
Margins are after VAT, marketplace commission, fulfilment, wholesale and shipping.</div>
<div class="banner">{banner}</div>
<div class="kpis">{kpi_html}</div>

<h2>Margins and prices</h2>
<div class="charts">{''.join(charts)}</div>

<h2>Margin by category</h2>
{_table(categories, [("category", "Category"), ("orders", "Orders"), ("units", "Units"),
                     ("gross_revenue_eur", "Gross"), ("net_margin_eur", "Net margin"), ("margin_pct", "Margin")],
        {**money, **pct})}

<div class="tables">
<div><h2>Top 5 listings by net margin</h2>{_table(top, listing_cols, {**money, **pct})}</div>
<div><h2>Bottom 5 listings by net margin</h2>{_table(bottom, listing_cols, {**money, **pct})}</div>
</div>

<h2>Active price alerts</h2>
<p class="muted">Latest observed price at or below the listing's alert threshold.</p>
{_table(alerts, [("sku", "SKU"), ("title", "Title"), ("marketplace", "Marketplace"),
                 ("latest_price_eur", "Latest price"), ("alert_threshold_eur", "Threshold"),
                 ("below_threshold_eur", "Below by"), ("last_seen", "Last seen")], money)}

<h2>Data quality</h2>
{checks_html}

<h2>Rows rejected during validation</h2>
{_table(rejects, [("table", "Table"), ("line", "Line"), ("reason", "Reason")])}

<footer>Built {generated} by <code>python -m dashboard.build</code> from {html.escape(db_path.name)}.</footer>
</main>
</body>
</html>
"""
    conn.close()
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(page, encoding="utf-8")
    return out_path


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build the HTML report from the pipeline database.")
    parser.add_argument("--out-dir", default="out", help="Pipeline output directory holding the database")
    parser.add_argument("--report", default=None, help="Report path (default: <out-dir>/report.html)")
    parser.add_argument("--seed", type=int, default=7, help="Seed used if the pipeline has to run first")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    out_dir = Path(args.out_dir)
    db_path = out_dir / DB_NAME
    if not db_path.exists():
        log.info("%s not found, running the pipeline on synthetic sample data first", db_path)
        code = run_pipeline(out_dir=out_dir, seed=args.seed)
        if code != 0:
            return code
    report = build_report(db_path, args.report or out_dir / "report.html")
    log.info("wrote %s", report)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
