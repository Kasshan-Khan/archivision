"""The backend on the internet answers only the web app."""
from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_key_is_needed_once_it_is_set(monkeypatch):
    assert client.get("/api/projects").status_code == 200
    monkeypatch.setenv("ARCHIVISION_API_KEY", "secret")
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/projects").status_code == 401
    assert client.get("/openapi.json").status_code == 401
    assert client.get("/api/projects", headers={"x-archivision-key": "wrong"}).status_code == 401
    assert client.get("/api/projects", headers={"x-archivision-key": "secret"}).status_code == 200
