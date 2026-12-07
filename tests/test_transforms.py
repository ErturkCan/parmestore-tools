"""SQL transforms on small hand-made inputs with exact expected outputs."""

import sqlite3

import pytest

from margin.calculate import calculate_margin
from pipeline.load import load
from pipeline.schema import LISTINGS, ORDERS, PRICE_HISTORY
from pipeline.transform import run_transforms
from pipeline.validate import validate_rows

LISTINGS_IN = [
    {"listing_id": "L1", "sku": "S1", "title": "Kitchen item", "category": "kitchen", "marketplace": "bol",
     "url": "https://example.invalid/1", "wholesale_eur": "4.50", "shipping_eur": "1.20",
     "list_price_eur": "18.99", "alert_threshold_eur": "16.00"},
    {"listing_id": "L2", "sku": "S2", "title": "Electronics item", "category": "electronics",
     "marketplace": "amazon_de", "url": "https://example.invalid/2", "wholesale_eur": "10.00",
     "shipping_eur": "2.00", "list_price_eur": "39.99", "alert_threshold_eur": "30.00"},
]
ORDERS_IN = [
    {"order_id": "O1", "listing_id": "L1", "order_date": "2024-03-01", "quantity": "2",
     "unit_price_eur": "18.99", "ship_country": "NL"},
    # Shipped to NL but sold on Amazon.de: German VAT applies, as in calculate_margin.
    {"order_id": "O2", "listing_id": "L2", "order_date": "2024-03-15", "quantity": "1",
     "unit_price_eur": "39.99", "ship_country": "NL"},
    {"order_id": "O3", "listing_id": "L1", "order_date": "2024-04-02", "quantity": "1",
     "unit_price_eur": "18.99", "ship_country": "BE"},
]
PRICES_IN = [  # deliberately out of date order
    {"url": "https://example.invalid/1", "observed_at": "2024-03-03", "price_eur": "15.99"},
    {"url": "https://example.invalid/2", "observed_at": "2024-03-02", "price_eur": "41.01"},
    {"url": "https://example.invalid/1", "observed_at": "2024-03-01", "price_eur": "18.99"},
    {"url": "https://example.invalid/2", "observed_at": "2024-03-01", "price_eur": "39.99"},
    {"url": "https://example.invalid/1", "observed_at": "2024-03-02", "price_eur": "17.50"},
]


def _rows(conn, sql):
    conn.row_factory = sqlite3.Row
    return [dict(r) for r in conn.execute(sql)]


@pytest.fixture
def conn(tmp_path):
    listings = validate_rows(LISTINGS, enumerate(LISTINGS_IN, 2))
    parents = {"listings.listing_id": {"L1", "L2"},
               "listings.url": {"https://example.invalid/1", "https://example.invalid/2"}}
    results = {
        "listings": listings,
        "orders": validate_rows(ORDERS, enumerate(ORDERS_IN, 2), parents),
        "price_history": validate_rows(PRICE_HISTORY, enumerate(PRICES_IN, 2), parents),
    }
    assert not any(r.rejects for r in results.values())
    conn = load(tmp_path / "t.db", results)
    # A tracker observation where the price could not be parsed must be ignored.
    conn.execute("INSERT INTO price_history (platform, url, title, price, fetched_at)"
                 " VALUES ('bol', 'https://example.invalid/1', 'Kitchen item', NULL, '2024-03-04')")
    run_transforms(conn)
    yield conn
    conn.close()


def test_order_margin_exact(conn):
    rows = _rows(conn, "SELECT order_id, vat_country, gross_revenue_eur, vat_eur, marketplace_fee_eur,"
                       " fulfillment_eur, wholesale_eur, shipping_eur, net_margin_eur, margin_pct"
                       " FROM order_margin ORDER BY order_id")
    assert rows == [
        {"order_id": "O1", "vat_country": "NL", "gross_revenue_eur": 37.98, "vat_eur": 6.6,
         "marketplace_fee_eur": 5.7, "fulfillment_eur": 3.6, "wholesale_eur": 9.0, "shipping_eur": 2.4,
         "net_margin_eur": 10.68, "margin_pct": 28.1},
        {"order_id": "O2", "vat_country": "DE", "gross_revenue_eur": 39.99, "vat_eur": 6.38,
         "marketplace_fee_eur": 3.2, "fulfillment_eur": 2.2, "wholesale_eur": 10.0, "shipping_eur": 2.0,
         "net_margin_eur": 16.21, "margin_pct": 40.5},
        {"order_id": "O3", "vat_country": "BE", "gross_revenue_eur": 18.99, "vat_eur": 3.3,
         "marketplace_fee_eur": 2.85, "fulfillment_eur": 1.8, "wholesale_eur": 4.5, "shipping_eur": 1.2,
         "net_margin_eur": 5.34, "margin_pct": 28.1},
    ]


def test_order_margin_matches_python_calculator(conn):
    for unit_margin, pct, price, marketplace, category, country, wholesale, shipping in conn.execute(
        "SELECT om.unit_net_margin, om.margin_pct, om.unit_price_eur, om.marketplace, om.category,"
        " om.vat_country, l.wholesale_eur, l.shipping_eur FROM order_margin om JOIN listings l USING (listing_id)"
    ):
        expected = calculate_margin(wholesale, shipping, price, marketplace, category, country)
        assert unit_margin == expected["net_margin_eur"]
        assert pct == expected["margin_pct"]


def test_margin_summaries_exact(conn):
    assert _rows(conn, "SELECT * FROM margin_by_month") == [
        {"order_month": "2024-03", "marketplace": "amazon_de", "orders": 1, "units": 1,
         "gross_revenue_eur": 39.99, "net_margin_eur": 16.21, "margin_pct": 40.5},
        {"order_month": "2024-03", "marketplace": "bol", "orders": 1, "units": 2,
         "gross_revenue_eur": 37.98, "net_margin_eur": 10.68, "margin_pct": 28.1},
        {"order_month": "2024-04", "marketplace": "bol", "orders": 1, "units": 1,
         "gross_revenue_eur": 18.99, "net_margin_eur": 5.34, "margin_pct": 28.1},
    ]
    assert _rows(conn, "SELECT category, orders, units, gross_revenue_eur, net_margin_eur, margin_pct"
                       " FROM margin_by_category") == [
        {"category": "electronics", "orders": 1, "units": 1, "gross_revenue_eur": 39.99,
         "net_margin_eur": 16.21, "margin_pct": 40.5},
        {"category": "kitchen", "orders": 2, "units": 3, "gross_revenue_eur": 56.97,
         "net_margin_eur": 16.02, "margin_pct": 28.1},
    ]


def test_price_summary_exact(conn):
    assert _rows(conn, "SELECT listing_id, observations, first_seen, last_seen, min_price_eur, max_price_eur,"
                       " avg_price_eur, first_price_eur, latest_price_eur, change_pct, distinct_prices"
                       " FROM price_summary") == [
        {"listing_id": "L1", "observations": 3, "first_seen": "2024-03-01", "last_seen": "2024-03-03",
         "min_price_eur": 15.99, "max_price_eur": 18.99, "avg_price_eur": 17.49, "first_price_eur": 18.99,
         "latest_price_eur": 15.99, "change_pct": -15.8, "distinct_prices": 3},
        {"listing_id": "L2", "observations": 2, "first_seen": "2024-03-01", "last_seen": "2024-03-02",
         "min_price_eur": 39.99, "max_price_eur": 41.01, "avg_price_eur": 40.5, "first_price_eur": 39.99,
         "latest_price_eur": 41.01, "change_pct": 2.6, "distinct_prices": 2},
    ]


def test_price_alerts_use_tracker_rule(conn):
    # L1: 15.99 <= 16.00 alerts. L2: 41.01 > 30.00 does not.
    assert _rows(conn, "SELECT listing_id, latest_price_eur, alert_threshold_eur, below_threshold_eur"
                       " FROM price_alerts") == [
        {"listing_id": "L1", "latest_price_eur": 15.99, "alert_threshold_eur": 16.0, "below_threshold_eur": 0.01},
    ]


def test_sql_matches_python_on_generated_data(pipeline_out):
    conn = sqlite3.connect(pipeline_out / "parmestore.db")
    rows = conn.execute(
        "SELECT om.unit_net_margin, om.margin_pct, om.unit_price_eur, om.marketplace, om.category,"
        " om.vat_country, l.wholesale_eur, l.shipping_eur FROM order_margin om JOIN listings l USING (listing_id)"
    ).fetchall()
    assert len(rows) > 1000
    mismatches = []
    for unit_margin, pct, price, marketplace, category, country, wholesale, shipping in rows:
        expected = calculate_margin(wholesale, shipping, price, marketplace, category, country)
        if (unit_margin, pct) != (expected["net_margin_eur"], expected["margin_pct"]):
            mismatches.append((unit_margin, pct, expected))
    assert mismatches == []
