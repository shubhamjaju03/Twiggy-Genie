import pytest
from fastapi.testclient import TestClient

from main import app


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("TWIGGY_DB", str(tmp_path / "test.sqlite3"))
    monkeypatch.setenv("LLM_KEY", "")
    with TestClient(app) as c:
        yield c
