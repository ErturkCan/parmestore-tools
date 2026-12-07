import socket

import pytest

from pipeline.run import run


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    """Tests never touch the network: live requests stay disabled and sockets cannot connect."""
    monkeypatch.delenv("PARMESTORE_ALLOW_NETWORK", raising=False)

    def blocked(*args, **kwargs):
        raise RuntimeError("network access is blocked in tests")

    monkeypatch.setattr(socket.socket, "connect", blocked)
    monkeypatch.setattr(socket, "create_connection", blocked)


@pytest.fixture(scope="session")
def pipeline_out(tmp_path_factory):
    """One full pipeline run on the default synthetic data, shared by tests that only read it."""
    root = tmp_path_factory.mktemp("pipeline")
    code = run(data_dir=root / "data", out_dir=root / "out", seed=7)
    assert code == 0
    return root / "out"
