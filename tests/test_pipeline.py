import csv
import json

from pipeline.run import EXPORTS, main, run


def test_outputs_and_summary(pipeline_out):
    for name in ("parmestore.db", "rejects.csv", "quality.json", "run_summary.json"):
        assert (pipeline_out / name).exists(), name
    for table in EXPORTS:
        assert (pipeline_out / f"{table}.csv").exists(), table

    summary = json.loads((pipeline_out / "run_summary.json").read_text())
    assert summary["synthetic"] is True
    assert summary["seed"] == 7
    assert summary["rows_rejected"] == {"listings": 1, "orders": 3, "price_history": 1}
    assert summary["quality_checks"]["failed"] == 0
    with (pipeline_out / "rejects.csv").open() as f:
        assert len(list(csv.DictReader(f))) == 5


def test_reruns_are_reproducible(tmp_path, pipeline_out):
    assert run(data_dir=tmp_path / "data", out_dir=tmp_path / "out", seed=7) == 0
    for table in EXPORTS:
        name = f"{table}.csv"
        assert (tmp_path / "out" / name).read_bytes() == (pipeline_out / name).read_bytes(), name


def test_validation_failure_exits_2(tmp_path):
    args = ["--data-dir", str(tmp_path / "data"), "--out-dir", str(tmp_path / "out"), "--max-reject-rate", "0"]
    assert main(args) == 2


def test_missing_input_exits_2(tmp_path):
    args = ["--data-dir", str(tmp_path / "nothing"), "--out-dir", str(tmp_path / "out"), "--no-generate"]
    assert main(args) == 2
