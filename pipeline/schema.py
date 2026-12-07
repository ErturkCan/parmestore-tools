"""Column contracts for the three input files.

The same definitions drive row validation (pipeline.validate) and the SQLite
tables the rows are loaded into (pipeline.load).
"""

from dataclasses import dataclass

from margin.fee_tables import BOL_FEES, FULFILLMENT_COST, VAT_RATES

MARKETPLACES = tuple(sorted(FULFILLMENT_COST))
CATEGORIES = tuple(sorted(k for k in BOL_FEES if k != "default"))
COUNTRIES = tuple(sorted(VAT_RATES))


@dataclass(frozen=True)
class Column:
    name: str
    kind: str  # "text", "int", "float" or "date" (ISO yyyy-mm-dd)
    min: float | None = None
    max: float | None = None
    choices: tuple[str, ...] | None = None

    @property
    def sql_type(self) -> str:
        return {"int": "INTEGER", "float": "REAL"}.get(self.kind, "TEXT")


@dataclass(frozen=True)
class Table:
    name: str
    file: str
    columns: tuple[Column, ...]
    # Each entry is a set of columns whose combined value must be unique.
    unique: tuple[tuple[str, ...], ...] = ()
    # (column, parent table, parent column)
    references: tuple[tuple[str, str, str], ...] = ()

    @property
    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]


LISTINGS = Table(
    name="listings",
    file="listings.csv",
    columns=(
        Column("listing_id", "text"),
        Column("sku", "text"),
        Column("title", "text"),
        Column("category", "text", choices=CATEGORIES),
        Column("marketplace", "text", choices=MARKETPLACES),
        Column("url", "text"),
        Column("wholesale_eur", "float", min=0.01, max=1000),
        Column("shipping_eur", "float", min=0, max=100),
        Column("list_price_eur", "float", min=0.01, max=5000),
        Column("alert_threshold_eur", "float", min=0, max=5000),
    ),
    unique=(("listing_id",), ("url",)),
)

ORDERS = Table(
    name="orders",
    file="orders.csv",
    columns=(
        Column("order_id", "text"),
        Column("listing_id", "text"),
        Column("order_date", "date"),
        Column("quantity", "int", min=1, max=100),
        Column("unit_price_eur", "float", min=0.01, max=5000),
        Column("ship_country", "text", choices=COUNTRIES),
    ),
    unique=(("order_id",),),
    references=(("listing_id", "listings", "listing_id"),),
)

# Loaded into the same price_history table that tracker.storage writes.
PRICE_HISTORY = Table(
    name="price_history",
    file="price_history.csv",
    columns=(
        Column("url", "text"),
        Column("observed_at", "date"),
        Column("price_eur", "float", min=0.01, max=5000),
    ),
    unique=(("url", "observed_at"),),
    references=(("url", "listings", "url"),),
)

TABLES = (LISTINGS, ORDERS, PRICE_HISTORY)
