"""Data-quality checks on the loaded and transformed database.

Every check is one SQL query returning a single number:

- "min_rows" checks pass when the number is at least the expected row count;
- all other checks count offending rows and pass only at zero.

Run on its own with `python -m pipeline.quality --db out/parmestore.db`.
The exit code is 1 if any check fails.
"""

import argparse
import json
import logging
import sqlite3
import sys
from dataclasses import asdict, dataclass

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Check:
    name: str
    kind: str  # row_count, null, range, unique, referential, consistency
    sql: str
    min_rows: int | None = None


@dataclass
class CheckResult:
    name: str
    kind: str
    value: int
    passed: bool
    expectation: str


def _row_count(table: str) -> Check:
    return Check(f"{table} has rows", "row_count", f"SELECT COUNT(*) FROM {table}", min_rows=1)


def _nulls(table: str, columns: list[str]) -> Check:
    condition = " OR ".join(f"{c} IS NULL" for c in columns)
    return Check(f"{table}: no nulls in {', '.join(columns)}", "null",
                 f"SELECT COUNT(*) FROM {table} WHERE {condition}")


CHECKS = [
    # Row counts: every stage produced something, and the transforms kept every order.
    _row_count("listings"),
    _row_count("orders"),
    _row_count("price_history"),
    _row_count("order_margin"),
    _row_count("price_summary"),
    Check("order_margin has one row per order", "consistency",
          "SELECT ABS((SELECT COUNT(*) FROM orders) - (SELECT COUNT(*) FROM order_margin))"),
    Check("price_summary has one row per tracked listing", "consistency",
          "SELECT ABS((SELECT COUNT(DISTINCT url) FROM price_history WHERE price IS NOT NULL)"
          " - (SELECT COUNT(*) FROM price_summary))"),
    Check("order totals add up to monthly totals", "consistency",
          "SELECT ABS(ROUND((SELECT SUM(net_margin_eur) FROM order_margin)"
          " - (SELECT SUM(net_margin_eur) FROM margin_by_month), 2)) > 0.05"),

    # Nulls in required columns.
    _nulls("listings", ["listing_id", "sku", "category", "marketplace", "url", "wholesale_eur",
                        "shipping_eur", "list_price_eur", "alert_threshold_eur"]),
    _nulls("orders", ["order_id", "listing_id", "order_date", "quantity", "unit_price_eur", "ship_country"]),
    _nulls("price_history", ["platform", "url", "price", "fetched_at"]),
    _nulls("order_margin", ["gross_revenue_eur", "vat_eur", "marketplace_fee_eur", "fulfillment_eur",
                            "net_margin_eur", "margin_pct"]),

    # Ranges.
    Check("orders: quantity between 1 and 100", "range",
          "SELECT COUNT(*) FROM orders WHERE quantity NOT BETWEEN 1 AND 100"),
    Check("orders: unit price above zero", "range",
          "SELECT COUNT(*) FROM orders WHERE unit_price_eur <= 0"),
    Check("orders: dates are ISO dates", "range",
          "SELECT COUNT(*) FROM orders WHERE date(order_date) IS NULL OR date(order_date) != order_date"),
    Check("price_history: price above zero", "range",
          "SELECT COUNT(*) FROM price_history WHERE price <= 0"),
    Check("order_margin: VAT and fees within gross revenue", "range",
          "SELECT COUNT(*) FROM order_margin WHERE vat_eur < 0 OR marketplace_fee_eur < 0"
          " OR vat_eur + marketplace_fee_eur > gross_revenue_eur"),
    Check("order_margin: margin_pct between -100 and 100", "range",
          "SELECT COUNT(*) FROM order_margin WHERE margin_pct NOT BETWEEN -100 AND 100"),

    # Uniqueness.
    Check("orders: order_id is unique", "unique",
          "SELECT COUNT(*) - COUNT(DISTINCT order_id) FROM orders"),
    Check("listings: listing_id is unique", "unique",
          "SELECT COUNT(*) - COUNT(DISTINCT listing_id) FROM listings"),
    Check("listings: url is unique", "unique",
          "SELECT COUNT(*) - COUNT(DISTINCT url) FROM listings"),

    # Referential integrity.
    Check("orders reference existing listings", "referential",
          "SELECT COUNT(*) FROM orders AS o LEFT JOIN listings AS l USING (listing_id)"
          " WHERE l.listing_id IS NULL"),
    Check("price_history references existing listings", "referential",
          "SELECT COUNT(*) FROM price_history AS p LEFT JOIN listings AS l ON l.url = p.url"
          " WHERE l.url IS NULL"),
    Check("listings have a fee rate and fulfilment cost", "referential",
          "SELECT COUNT(*) FROM listings AS l"
          " LEFT JOIN fee_rates AS f ON f.marketplace = l.marketplace AND f.category = l.category"
          " LEFT JOIN fulfillment_costs AS c ON c.marketplace = l.marketplace"
          " WHERE f.rate IS NULL OR c.cost_eur IS NULL"),
    Check("orders ship to a country with a VAT rate", "referential",
          "SELECT COUNT(*) FROM orders AS o LEFT JOIN vat_rates AS v ON v.country = o.ship_country"
          " WHERE v.rate IS NULL"),
]


def run_checks(conn: sqlite3.Connection, checks=CHECKS) -> list[CheckResult]:
    results = []
    for check in checks:
        try:
            value = conn.execute(check.sql).fetchone()[0]
        except sqlite3.Error as exc:
            # A missing table or column is a failure, not a crash.
            log.error("FAIL %s: query error: %s", check.name, exc)
            results.append(CheckResult(check.name, check.kind, -1, False, f"query error: {exc}"))
            continue
        value = int(value or 0)
        if check.min_rows is not None:
            passed, expectation = value >= check.min_rows, f">= {check.min_rows}"
        else:
            passed, expectation = value == 0, "0"
        results.append(CheckResult(check.name, check.kind, value, passed, expectation))
        if passed:
            log.info("pass %s (%d)", check.name, value)
        else:
            log.error("FAIL %s: got %d, expected %s", check.name, value, expectation)
    return results


def write_results(results: list[CheckResult], path) -> None:
    with open(path, "w", encoding="utf-8") as f:
        json.dump([asdict(r) for r in results], f, indent=2)
        f.write("\n")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Run data-quality checks against a pipeline database.")
    parser.add_argument("--db", default="out/parmestore.db")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
    conn = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    results = run_checks(conn)
    failed = [r for r in results if not r.passed]
    print(f"{len(results) - len(failed)} of {len(results)} checks passed", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
