"""Run the SQL transforms in pipeline/sql in file-name order."""

import logging
import sqlite3
from pathlib import Path

SQL_DIR = Path(__file__).parent / "sql"

log = logging.getLogger(__name__)


def sql_files(sql_dir=SQL_DIR) -> list[Path]:
    return sorted(Path(sql_dir).glob("*.sql"))


def run_transforms(conn: sqlite3.Connection, sql_dir=SQL_DIR) -> list[str]:
    """Execute each .sql file and return the file names that ran."""
    ran = []
    for path in sql_files(sql_dir):
        log.info("running %s", path.name)
        conn.executescript(path.read_text(encoding="utf-8"))
        ran.append(path.name)
    conn.commit()
    return ran
