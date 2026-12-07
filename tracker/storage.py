import sqlite3
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path("data/prices.db")

PRICE_HISTORY_DDL = """
    CREATE TABLE IF NOT EXISTS price_history (
        id        INTEGER PRIMARY KEY AUTOINCREMENT,
        platform  TEXT,
        url       TEXT,
        title     TEXT,
        price     REAL,
        fetched_at TEXT
    )
"""


def init_db(db_path=DB_PATH):
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path)
    conn.execute(PRICE_HISTORY_DDL)
    conn.commit()
    conn.close()


def save_price(record: dict, db_path=DB_PATH, fetched_at: str | None = None):
    conn = sqlite3.connect(db_path)
    conn.execute(
        "INSERT INTO price_history (platform, url, title, price, fetched_at) VALUES (?,?,?,?,?)",
        (record["platform"], record["url"], record["title"],
         record["price"], fetched_at or datetime.now(timezone.utc).isoformat())
    )
    conn.commit()
    conn.close()


def get_history(url: str, limit: int = 30, db_path=DB_PATH) -> list[dict]:
    conn = sqlite3.connect(db_path)
    rows = conn.execute(
        "SELECT platform, price, fetched_at FROM price_history WHERE url=? ORDER BY fetched_at DESC LIMIT ?",
        (url, limit)
    ).fetchall()
    conn.close()
    return [{"platform": r[0], "price": r[1], "fetched_at": r[2]} for r in rows]
