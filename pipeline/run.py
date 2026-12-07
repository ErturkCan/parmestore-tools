"""Run the sample-data pipeline end to end.

    python -m pipeline.run

generate (synthetic) -> validate -> load into SQLite -> SQL transforms
-> quality checks -> CSV/JSON outputs.

Exit codes: 0 success, 1 a quality check failed, 2 validation stopped the run.
"""

import argparse
import csv
import json
import logging
import sqlite3
import sys
from pathlib import Path

from tracker.alerts import check_threshold

from . import generate as gen
from .load import load
from .quality import run_checks, write_results
from .transform import run_transforms
from .validate import SchemaError, validate_dir, write_rejects

log = logging.getLogger("pipeline")

DB_NAME = "parmestore.db"
EXPORTS = ("margin_by_month", "margin_by_category", "price_summary", "price_alerts")


def export_table(conn: sqlite3.Connection, table: str, path: Path) -> int:
    cur = conn.execute(f"SELECT * FROM {table}")
    rows = cur.fetchall()
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow([d[0] for d in cur.description])
        writer.writerows(rows)
    return len(rows)


def run(data_dir=gen.DEFAULT_DIR, out_dir="out", seed: int = gen.DEFAULT_SEED, generate: bool = True,
        max_reject_rate: float = 0.05) -> int:
    data_dir, out_dir = Path(data_dir), Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    if generate:
        manifest = gen.generate(data_dir, seed=seed)
        log.info("generated synthetic data in %s (seed %d): %s", data_dir, seed, manifest["rows"])
    manifest_path = data_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text()) if manifest_path.exists() else {"synthetic": False}

    try:
        results = validate_dir(data_dir, max_reject_rate=max_reject_rate)
    except SchemaError as exc:
        log.error("validation stopped the run: %s", exc)
        return 2
    n_rejects = write_rejects(results, out_dir / "rejects.csv")

    db_path = out_dir / DB_NAME
    conn = load(db_path, results)
    log.info("loaded %s", {name: len(r.rows) for name, r in results.items()})

    ran = run_transforms(conn)

    checks = run_checks(conn)
    write_results(checks, out_dir / "quality.json")
    failed = [c for c in checks if not c.passed]

    exported = {table: export_table(conn, table, out_dir / f"{table}.csv") for table in EXPORTS}

    for name, title, price, threshold in conn.execute(
        "SELECT listing_id, title, latest_price_eur, alert_threshold_eur FROM price_alerts"
    ):
        check_threshold(price, threshold, f"{name} {title}")

    summary = {
        "synthetic": bool(manifest.get("synthetic")),
        "seed": manifest.get("seed"),
        "data_dir": str(data_dir),
        "database": str(db_path),
        "rows_loaded": {name: len(r.rows) for name, r in results.items()},
        "rows_rejected": {name: len(r.rejects) for name, r in results.items()},
        "transforms": ran,
        "exports": exported,
        "quality_checks": {"passed": len(checks) - len(failed), "failed": len(failed)},
    }
    (out_dir / "run_summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    conn.close()

    log.info("%d rows rejected, see %s", n_rejects, out_dir / "rejects.csv")
    if failed:
        log.error("%d of %d quality checks failed: %s", len(failed), len(checks),
                  "; ".join(c.name for c in failed))
        return 1
    log.info("all %d quality checks passed; outputs in %s", len(checks), out_dir)
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run the pipeline on synthetic sample data.")
    parser.add_argument("--data-dir", default=str(gen.DEFAULT_DIR))
    parser.add_argument("--out-dir", default="out")
    parser.add_argument("--seed", type=int, default=gen.DEFAULT_SEED)
    parser.add_argument("--no-generate", action="store_true",
                        help="Validate and load the CSV files already in --data-dir")
    parser.add_argument("--max-reject-rate", type=float, default=0.05)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s", stream=sys.stderr)
    return run(args.data_dir, args.out_dir, args.seed, not args.no_generate, args.max_reject_rate)


if __name__ == "__main__":
    raise SystemExit(main())
