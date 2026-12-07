"""Seeded generator for SYNTHETIC listings, orders and price history.

Nothing written here is a ParmeStore record. Every identifier starts with
"SYN-", every URL uses the reserved .invalid domain, and a manifest.json next
to the CSV files states that the data is synthetic and which seed produced it.
The same seed always produces byte-identical files.

A handful of deliberately invalid rows are mixed in (unless disabled) so the
validation step has something real to reject.
"""

import argparse
import csv
import json
import math
import random
from datetime import date, timedelta
from pathlib import Path

from margin.fee_tables import FULFILLMENT_COST

from .schema import CATEGORIES, LISTINGS, MARKETPLACES, ORDERS, PRICE_HISTORY

DEFAULT_SEED = 7
DEFAULT_DIR = Path("data/synthetic")
START = date(2024, 1, 1)
DAYS = 366  # one calendar year of synthetic history

NOTE = (
    "Synthetic sample data produced by pipeline.generate. "
    "It is not ParmeStore data and does not describe any real product, order or price."
)


def _money(x: float) -> str:
    return f"{x:.2f}"


def _shelf_price(x: float) -> float:
    """Round up to a .99 price point."""
    return math.floor(x) + 0.99


def _listings(rng: random.Random, n: int) -> list[dict]:
    rows = []
    for i in range(1, n + 1):
        sku = f"SYN-{i:04d}"
        category = rng.choice(CATEGORIES)
        marketplace = rng.choice(MARKETPLACES)
        wholesale = round(rng.uniform(1.5, 14.0), 2)
        shipping = round(rng.uniform(0.4, 2.5), 2)
        markup = rng.uniform(1.5, 3.4)
        list_price = _shelf_price((wholesale + shipping) * markup + FULFILLMENT_COST[marketplace])
        threshold = round(list_price * rng.uniform(0.85, 0.95), 2)
        rows.append({
            "listing_id": f"SYN-L{i:03d}",
            "sku": sku,
            "title": f"Synthetic {category.replace('_', ' ')} item {i:03d}",
            "category": category,
            "marketplace": marketplace,
            "url": f"https://example.invalid/synthetic/{marketplace}/{sku}",
            "wholesale_eur": _money(wholesale),
            "shipping_eur": _money(shipping),
            "list_price_eur": _money(list_price),
            "alert_threshold_eur": _money(threshold),
        })
    return rows


def _price_paths(rng: random.Random, listings: list[dict]) -> dict[str, list[float]]:
    """One price per listing per day: flat for stretches, then a change around list price."""
    paths = {}
    for listing in listings:
        base = float(listing["list_price_eur"])
        price = base
        path = []
        for _ in range(DAYS):
            if rng.random() < 0.04:
                price = round(base * rng.uniform(0.82, 1.12), 2)
            path.append(price)
        paths[listing["listing_id"]] = path
    return paths


def _orders(rng: random.Random, listings: list[dict], paths: dict[str, list[float]]) -> list[dict]:
    rates = {row["listing_id"]: rng.uniform(0.05, 0.6) for row in listings}
    rows = []
    for day in range(DAYS):
        current = START + timedelta(days=day)
        season = 1.5 if current.month in (11, 12) else 1.0
        for listing in listings:
            lid = listing["listing_id"]
            price = paths[lid][day]
            # Cheaper than list price sells a little more often, and the reverse.
            rate = rates[lid] * season * (float(listing["list_price_eur"]) / price) ** 2
            if rng.random() >= min(rate, 0.95):
                continue
            if listing["marketplace"] == "amazon_de":
                country = "DE"
            else:
                country = "NL" if rng.random() < 0.8 else "BE"
            rows.append({
                "order_id": f"SYN-O{len(rows) + 1:06d}",
                "listing_id": lid,
                "order_date": current.isoformat(),
                "quantity": str(rng.choices([1, 2, 3], weights=[85, 12, 3])[0]),
                "unit_price_eur": _money(price),
                "ship_country": country,
            })
    return rows


def _price_history(listings: list[dict], paths: dict[str, list[float]]) -> list[dict]:
    rows = []
    for listing in listings:
        for day, price in enumerate(paths[listing["listing_id"]]):
            rows.append({
                "url": listing["url"],
                "observed_at": (START + timedelta(days=day)).isoformat(),
                "price_eur": _money(price),
            })
    return rows


def _inject_bad_rows(rng: random.Random, listings, orders, prices) -> int:
    """Insert deliberately invalid rows at seeded positions. Returns the count."""
    bad_listing = dict(listings[0], listing_id="SYN-L900", sku="SYN-0900", title="Synthetic invalid listing",
                       url="https://example.invalid/synthetic/SYN-0900", marketplace="ebay")
    bad_orders = [
        dict(orders[0], order_id="SYN-O900001", quantity="0"),
        dict(orders[0], order_id="SYN-O900002", listing_id="SYN-L999"),
        dict(orders[0], order_id="SYN-O900003", order_date=""),
    ]
    bad_prices = [dict(prices[0], observed_at="2025-01-01", price_eur="-1.00")]
    for rows, bad in ((listings, [bad_listing]), (orders, bad_orders), (prices, bad_prices)):
        for row in bad:
            rows.insert(rng.randrange(len(rows) + 1), row)
    return 1 + len(bad_orders) + len(bad_prices)


def _write_csv(path: Path, fieldnames: list[str], rows: list[dict]) -> None:
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def generate(out_dir=DEFAULT_DIR, seed: int = DEFAULT_SEED, n_listings: int = 40, bad_rows: bool = True) -> dict:
    """Write listings.csv, orders.csv, price_history.csv and manifest.json to out_dir."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)

    listings = _listings(rng, n_listings)
    paths = _price_paths(rng, listings)
    orders = _orders(rng, listings, paths)
    prices = _price_history(listings, paths)
    n_bad = _inject_bad_rows(rng, listings, orders, prices) if bad_rows else 0

    _write_csv(out_dir / LISTINGS.file, LISTINGS.column_names, listings)
    _write_csv(out_dir / ORDERS.file, ORDERS.column_names, orders)
    _write_csv(out_dir / PRICE_HISTORY.file, PRICE_HISTORY.column_names, prices)

    manifest = {
        "synthetic": True,
        "note": NOTE,
        "seed": seed,
        "period": [START.isoformat(), (START + timedelta(days=DAYS - 1)).isoformat()],
        "rows": {"listings": len(listings), "orders": len(orders), "price_history": len(prices)},
        "deliberately_invalid_rows": n_bad,
    }
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Generate synthetic sample data (not ParmeStore data).")
    parser.add_argument("--out-dir", default=str(DEFAULT_DIR))
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--listings", type=int, default=40)
    parser.add_argument("--no-bad-rows", action="store_true", help="Skip the deliberately invalid rows")
    args = parser.parse_args(argv)
    manifest = generate(args.out_dir, args.seed, args.listings, bad_rows=not args.no_bad_rows)
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
