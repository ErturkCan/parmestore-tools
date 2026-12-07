"""Load validated rows and reference tables into SQLite."""

import sqlite3
from pathlib import Path

from margin.fee_tables import AMAZON_DE_FEES, BOL_FEES, FULFILLMENT_COST, VAT_RATES
from tracker.storage import init_db

from .schema import LISTINGS, ORDERS, Table

# Fee tables keyed by the marketplace names used in margin.calculate.
FEES_BY_MARKETPLACE = {"bol": BOL_FEES, "amazon_de": AMAZON_DE_FEES}


def _create_table(conn: sqlite3.Connection, table: Table) -> None:
    cols = ",\n    ".join(f"{c.name} {c.sql_type}" for c in table.columns)
    conn.execute(f"CREATE TABLE {table.name} (\n    {cols}\n)")


def load_reference_tables(conn: sqlite3.Connection) -> None:
    """Copy the fee, fulfilment and VAT assumptions from margin.fee_tables.

    The SQL transforms read these tables, so the Python calculator and the SQL
    share one source of rates.
    """
    conn.execute("CREATE TABLE fee_rates (marketplace TEXT, category TEXT, rate REAL)")
    conn.execute("CREATE TABLE fulfillment_costs (marketplace TEXT, cost_eur REAL)")
    conn.execute("CREATE TABLE vat_rates (country TEXT, rate REAL)")
    conn.executemany(
        "INSERT INTO fee_rates VALUES (?, ?, ?)",
        [(m, cat, rate) for m, table in FEES_BY_MARKETPLACE.items() for cat, rate in table.items()],
    )
    conn.executemany("INSERT INTO fulfillment_costs VALUES (?, ?)", FULFILLMENT_COST.items())
    conn.executemany("INSERT INTO vat_rates VALUES (?, ?)", VAT_RATES.items())


def create_database(db_path) -> sqlite3.Connection:
    """Create a fresh database with input, price_history and reference tables."""
    db_path = Path(db_path)
    if db_path.exists():
        db_path.unlink()
    init_db(db_path)  # price_history, same schema the live tracker uses
    conn = sqlite3.connect(db_path)
    _create_table(conn, LISTINGS)
    _create_table(conn, ORDERS)
    load_reference_tables(conn)
    conn.commit()
    return conn


def insert_rows(conn: sqlite3.Connection, table: Table, rows: list[dict]) -> None:
    names = table.column_names
    conn.executemany(
        f"INSERT INTO {table.name} ({', '.join(names)}) VALUES ({', '.join('?' for _ in names)})",
        [tuple(row[n] for n in names) for row in rows],
    )


def insert_price_history(conn: sqlite3.Connection, rows: list[dict], listings: list[dict]) -> None:
    """Map validated price rows onto tracker.storage's price_history columns."""
    by_url = {row["url"]: row for row in listings}
    conn.executemany(
        "INSERT INTO price_history (platform, url, title, price, fetched_at) VALUES (?, ?, ?, ?, ?)",
        [
            (by_url[r["url"]]["marketplace"], r["url"], by_url[r["url"]]["title"], r["price_eur"], r["observed_at"])
            for r in rows
        ],
    )


def load(db_path, results) -> sqlite3.Connection:
    """Create the database and load the validated rows from pipeline.validate."""
    conn = create_database(db_path)
    listings = results["listings"].rows
    insert_rows(conn, LISTINGS, listings)
    insert_rows(conn, ORDERS, results["orders"].rows)
    insert_price_history(conn, results["price_history"].rows, listings)
    conn.commit()
    return conn
