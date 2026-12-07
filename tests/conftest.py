import pytest

from pipeline.run import run


@pytest.fixture(scope="session")
def pipeline_out(tmp_path_factory):
    """One full pipeline run on the default synthetic data, shared by tests that only read it."""
    root = tmp_path_factory.mktemp("pipeline")
    code = run(data_dir=root / "data", out_dir=root / "out", seed=7)
    assert code == 0
    return root / "out"
