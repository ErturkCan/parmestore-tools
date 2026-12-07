import json

from pipeline.generate import generate
from pipeline.validate import validate_dir

FILES = ("listings.csv", "orders.csv", "price_history.csv", "manifest.json")


def test_same_seed_gives_identical_files(tmp_path):
    generate(tmp_path / "a", seed=11)
    generate(tmp_path / "b", seed=11)
    for name in FILES:
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes(), name


def test_different_seed_gives_different_data(tmp_path):
    generate(tmp_path / "a", seed=1)
    generate(tmp_path / "b", seed=2)
    assert (tmp_path / "a" / "orders.csv").read_bytes() != (tmp_path / "b" / "orders.csv").read_bytes()


def test_output_is_labelled_synthetic(tmp_path):
    manifest = generate(tmp_path, seed=3)
    assert manifest["synthetic"] is True
    assert "not ParmeStore data" in manifest["note"]
    assert json.loads((tmp_path / "manifest.json").read_text())["seed"] == 3

    results = validate_dir(tmp_path)
    for row in results["listings"].rows:
        assert row["sku"].startswith("SYN-")
        assert row["url"].startswith("https://example.invalid/")
    assert all(row["order_id"].startswith("SYN-O") for row in results["orders"].rows)


def test_deliberately_invalid_rows_can_be_switched_off(tmp_path):
    with_bad = generate(tmp_path / "a", seed=5)
    without = generate(tmp_path / "b", seed=5, bad_rows=False)
    assert with_bad["deliberately_invalid_rows"] == 5
    assert without["deliberately_invalid_rows"] == 0
    assert sum(len(r.rejects) for r in validate_dir(tmp_path / "a").values()) == 5
    assert sum(len(r.rejects) for r in validate_dir(tmp_path / "b").values()) == 0
