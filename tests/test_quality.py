import shutil
import sqlite3

from pipeline.quality import main, run_checks


def _failed(conn):
    return {r.name for r in run_checks(conn) if not r.passed}


def _copy_db(pipeline_out, tmp_path):
    db = tmp_path / "copy.db"
    shutil.copy(pipeline_out / "parmestore.db", db)
    return db


def test_clean_pipeline_output_passes(pipeline_out):
    conn = sqlite3.connect(pipeline_out / "parmestore.db")
    results = run_checks(conn)
    assert len(results) >= 20
    assert {r.kind for r in results} == {"row_count", "consistency", "null", "range", "unique", "referential"}
    assert [r.name for r in results if not r.passed] == []
    assert main(["--db", str(pipeline_out / "parmestore.db")]) == 0


def test_bad_rows_fail_the_matching_checks(pipeline_out, tmp_path):
    db = _copy_db(pipeline_out, tmp_path)
    conn = sqlite3.connect(db)
    conn.execute("INSERT INTO orders VALUES ('X1', 'NO-SUCH-LISTING', '2024-05-01', 0, 10.0, 'NL')")
    conn.execute("INSERT INTO orders VALUES ('X1', 'SYN-L001', '2024-13-45', 1, 10.0, 'FR')")
    conn.execute("INSERT INTO price_history (platform, url, title, price, fetched_at)"
                 " VALUES ('bol', 'https://example.invalid/unknown', 't', NULL, '2024-05-01')")
    conn.commit()

    assert _failed(conn) == {
        "order_margin has one row per order",
        "price_history: no nulls in platform, url, price, fetched_at",
        "orders: quantity between 1 and 100",
        "orders: dates are ISO dates",
        "orders: order_id is unique",
        "orders reference existing listings",
        "price_history references existing listings",
        "orders ship to a country with a VAT rate",
    }
    conn.close()
    assert main(["--db", str(db)]) == 1


def test_empty_tables_fail_row_counts(pipeline_out, tmp_path):
    db = _copy_db(pipeline_out, tmp_path)
    conn = sqlite3.connect(db)
    conn.execute("DELETE FROM orders")
    conn.execute("DELETE FROM order_margin")
    conn.commit()
    assert {"orders has rows", "order_margin has rows"} <= _failed(conn)


def test_missing_table_is_a_failure_not_a_crash(tmp_path):
    conn = sqlite3.connect(tmp_path / "empty.db")
    results = run_checks(conn)
    assert results and not any(r.passed for r in results)
    assert all(r.value == -1 for r in results)
