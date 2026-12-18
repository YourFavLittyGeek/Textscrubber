"""Every test gets its own Accio data area and keys folder, so nothing touches the real user profile."""
import pytest


@pytest.fixture(autouse=True)
def _accio_dirs(tmp_path_factory, monkeypatch):
    base = tmp_path_factory.mktemp("accio-data")
    monkeypatch.setenv("ACCIO_DATA_DIR", str(base / "appdata"))
    monkeypatch.setenv("ACCIO_KEYS_DIR", str(base / "keys"))
    yield
