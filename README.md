# ParmeStore tools

[![Checks](https://github.com/ErturkCan/parmestore-tools/actions/workflows/check.yml/badge.svg)](https://github.com/ErturkCan/parmestore-tools/actions/workflows/check.yml)

Small Python tools for questions I dealt with through ParmeStore: what is left after costs, how prices move, and which listings are worth looking into. I ran ParmeStore from March 2022 until I sold it in November 2025; this repository collects tools and experiments from that work.

Everything below runs with Python 3.11 or later. Set up once from the repository root:

```bash
make venv            # python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
```

## Start with the margin calculator

This command uses only the Python standard library:

```bash
python -m margin.calculate --wholesale 4.50 --shipping 1.20 --sale-price 18.99 --marketplace bol
```

It separates VAT included in the sale price, marketplace commission, fulfilment, wholesale and shipping. The fee tables are illustrative assumptions, not current marketplace quotations or a complete tax model. Check and adjust `margin/fee_tables.py` before using the output for a business decision.

## Sample-data pipeline

```bash
make pipeline        # same as: python -m pipeline.run
```

The pipeline runs on synthetic data only. I do not publish ParmeStore's order or supplier data, so `pipeline/generate.py` creates a year of listings, orders and daily prices from a fixed seed. Every id starts with `SYN-`, every URL uses the reserved `.invalid` domain, and `data/synthetic/manifest.json` records that the data is synthetic and which seed made it. The same seed gives byte-identical files.

```mermaid
flowchart LR
    G["pipeline.generate<br/>seeded synthetic CSVs"] --> V["pipeline.validate<br/>schema, ranges, keys"]
    V -- "rejected rows" --> R["out/rejects.csv"]
    V -- "valid rows" --> L["pipeline.load<br/>SQLite"]
    F["margin/fee_tables.py<br/>fees, fulfilment, VAT"] --> L
    L --> T["pipeline/sql/*.sql<br/>transforms"]
    T --> Q["pipeline.quality<br/>checks"]
    Q --> O["out/*.csv, quality.json,<br/>run_summary.json"]
    T --> D["dashboard.build<br/>out/report.html"]
```

1. **Generate.** Listings, orders and price history as CSV. A few deliberately invalid rows (an unknown marketplace, a zero quantity, a missing date, an order for a listing that does not exist, a negative price) are mixed in so validation has real work to do. `--no-bad-rows` leaves them out.
2. **Validate.** `pipeline/schema.py` defines types, required fields, allowed values, ranges, unique keys and references. Each rejected row is logged with its file, line and reason and written to `out/rejects.csv`. A missing column, or more than 5% of a file rejected, stops the run.
3. **Load.** Valid rows go into SQLite. Price observations use the same `price_history` table as the live tracker (`tracker/storage.py`), and the fee, fulfilment and VAT tables are copied from `margin/fee_tables.py`, so the calculator and the SQL share one set of rates.
4. **Transform.** The `.sql` files in `pipeline/sql/` run in order: margin per order after VAT, commission, fulfilment, wholesale and shipping; monthly, category and listing rollups; a price summary per listing; and price alerts using the tracker's rule (latest price at or below the threshold). The per-order margin follows `calculate_margin` step by step, and a test checks that both give the same result for every generated order.
5. **Check and export.** The quality checks below run against the database, then the rollups, price summary and alerts are written to `out/` as CSV, with `quality.json` and `run_summary.json`.

`python -m pipeline.run --no-generate --data-dir <dir>` runs the same steps on CSV files you supply in the same format.

## Report

```bash
make dashboard       # same as: python -m dashboard.build
```

This writes `out/report.html`, a single file with the charts embedded, so it opens offline. It shows margin by month, marketplace and category, the spread of order margins, price history for listings with an active alert, the top and bottom listings, the alerts, every quality check and the rejected rows. If the database does not exist yet, it runs the pipeline first.

![Report built from synthetic sample data](docs/dashboard_preview.png)

*Illustrative: generated from synthetic sample data.* None of these numbers are ParmeStore figures. `make preview` retakes the screenshot with a local Chrome.

## Data-quality checks

```bash
make quality         # same as: python -m pipeline.quality --db out/parmestore.db
```

`pipeline/quality.py` holds each check as one SQL query:

- row counts: every input and output table has rows, `order_margin` has exactly one row per order, and the monthly totals add up to the order totals;
- nulls in required columns;
- ranges: quantities, prices, ISO dates, VAT and fees within gross revenue, margin percentages;
- unique order ids, listing ids and listing URLs;
- references: orders and price rows point at existing listings, and every listing and order has a fee rate, fulfilment cost and VAT rate.

Any failed check is logged and the command exits with code 1; `pipeline.run` does the same. A validation stop exits with 2.

## Price tracking and listing comparison

These commands make live web requests, so they only run with `--live`:

```bash
python -m tracker.run --products data/watchlist.csv --interval 3600 --live
python -m gap_finder.scan --category kitchen --min-reviews 50 --max-results 20 --output gap_results.csv --live
```

Replace the sample watchlist with listings you want to check. The tracker stores observations in `data/prices.db` and prints threshold alerts. The scanner compares bol.com listings with the first Amazon.de search result and writes a ranked CSV.

The scrapers are for personal research, and each marketplace's terms of use apply. All requests go through `common/http_client.py`, which sends a User-Agent naming this project, waits at least five seconds between requests to the same host, uses timeouts, retries with exponential backoff (honouring `Retry-After`) and skips any URL that robots.txt disallows. The commands refuse to run when `CI` is set, and the tests block network access and mock every request.

The HTML selectors can stop working when a site changes or blocks a request. A missing search result is not proof of a market gap, and the first result may be a different product. Scores are a rough review order, not validated demand estimates.

## Tests

```bash
make lint            # ruff check .
make test            # pytest
make check           # lint, tests, pipeline, quality checks and report
```

The tests cover generator determinism, validation reasons and logging, the SQL transforms on small inputs with exact expected outputs, the quality checks on clean and corrupted databases, the report build, the HTTP client (opt-in, robots.txt, retries, rate limiting) and the original margin and scanner behaviour. CI runs `make lint`, `make test` and the pipeline, quality checks and report on Python 3.11 and 3.12, and keeps the report as a build artifact.

## Layout

- `margin/`: cost calculation and example fee/VAT tables.
- `tracker/`: fetchers, SQLite history and console alerts.
- `gap_finder/`: listing search and a simple scoring rule.
- `common/http_client.py`: the rate-limited, robots.txt-aware client used by the fetchers.
- `pipeline/`: synthetic data generator, schema validation, SQLite load, SQL transforms and quality checks.
- `dashboard/`: the HTML report.
- `config/config.example.toml`: example settings; the CLI currently takes arguments directly and does not load this file.
