import csv
import logging

import pytest

from pipeline.generate import generate
from pipeline.schema import LISTINGS, ORDERS, Column
from pipeline.validate import SchemaError, parse_value, read_csv, validate_dir, validate_rows

LISTING = {
    "listing_id": "L1", "sku": "S1", "title": "Test item", "category": "kitchen", "marketplace": "bol",
    "url": "https://example.invalid/1", "wholesale_eur": "4.50", "shipping_eur": "1.20",
    "list_price_eur": "18.99", "alert_threshold_eur": "16.00",
}
ORDER = {
    "order_id": "O1", "listing_id": "L1", "order_date": "2024-03-01", "quantity": "2",
    "unit_price_eur": "18.99", "ship_country": "NL",
}
PARENTS = {"listings.listing_id": {"L1"}}


def test_parse_value_converts_types():
    assert parse_value(Column("q", "int", min=1), " 3 ") == 3
    assert parse_value(Column("p", "float"), "18.99") == 18.99
    assert parse_value(Column("d", "date"), "2024-02-29") == "2024-02-29"
    assert parse_value(Column("c", "text", choices=("bol",)), "bol") == "bol"


@pytest.mark.parametrize("column,raw,reason", [
    (Column("q", "int"), "", "q is missing"),
    (Column("q", "int"), "two", "q='two' is not an integer"),
    (Column("p", "float"), "abc", "p='abc' is not a number"),
    (Column("p", "float"), "nan", "p='nan' is not a finite number"),
    (Column("p", "float", min=0.01), "-1", "p='-1' is below the minimum 0.01"),
    (Column("q", "int", max=100), "101", "q='101' is above the maximum 100"),
    (Column("d", "date"), "2024-02-30", "d='2024-02-30' is not an ISO date"),
    (Column("m", "text", choices=("amazon_de", "bol")), "ebay", "m='ebay' is not one of amazon_de, bol"),
])
def test_parse_value_reasons(column, raw, reason):
    with pytest.raises(ValueError) as exc:
        parse_value(column, raw)
    assert str(exc.value) == reason


def test_valid_rows_pass_through_typed():
    result = validate_rows(ORDERS, [(2, ORDER)], PARENTS)
    assert result.rejects == []
    assert result.rows == [{
        "order_id": "O1", "listing_id": "L1", "order_date": "2024-03-01", "quantity": 2,
        "unit_price_eur": 18.99, "ship_country": "NL",
    }]


def test_rejects_are_explicit_and_logged(caplog):
    rows = [
        (2, ORDER),
        (3, dict(ORDER, order_id="O2", quantity="0")),
        (4, dict(ORDER, order_id="O3", listing_id="L404")),
        (5, dict(ORDER, order_id="O1")),  # duplicate key
        (6, dict(ORDER, order_id="O4", ship_country="FR")),
    ]
    with caplog.at_level(logging.WARNING, logger="pipeline.validate"):
        result = validate_rows(ORDERS, rows, PARENTS)

    assert [r["order_id"] for r in result.rows] == ["O1"]
    assert [(r.line, r.reason) for r in result.rejects] == [
        (3, "quantity='0' is below the minimum 1"),
        (4, "listing_id='L404' has no matching listings.listing_id"),
        (5, "duplicate order_id O1"),
        (6, "ship_country='FR' is not one of BE, DE, NL"),
    ]
    assert "rejected orders.csv line 4: listing_id='L404' has no matching listings.listing_id" in caplog.text
    assert len(caplog.records) == 4


def test_duplicate_url_is_rejected():
    result = validate_rows(LISTINGS, [(2, LISTING), (3, dict(LISTING, listing_id="L2"))])
    assert [r.reason for r in result.rejects] == ["duplicate url https://example.invalid/1"]


def test_missing_column_fails_the_file(tmp_path):
    path = tmp_path / "orders.csv"
    with path.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=[c for c in ORDER if c != "quantity"])
        writer.writeheader()
    with pytest.raises(SchemaError, match="missing column"):
        list(read_csv(ORDERS, path))


def test_too_many_rejects_stops_the_run(tmp_path):
    generate(tmp_path, seed=7)  # includes one invalid listing out of 41
    with pytest.raises(SchemaError, match="above the allowed rate"):
        validate_dir(tmp_path, max_reject_rate=0.01)


def test_generated_bad_rows_are_the_only_rejects(tmp_path):
    generate(tmp_path, seed=7)
    results = validate_dir(tmp_path)
    reasons = sorted(r.reason for result in results.values() for r in result.rejects)
    assert reasons == [
        "listing_id='SYN-L999' has no matching listings.listing_id",
        "marketplace='ebay' is not one of amazon_de, bol",
        "order_date is missing",
        "price_eur='-1.00' is below the minimum 0.01",
        "quantity='0' is below the minimum 1",
    ]
