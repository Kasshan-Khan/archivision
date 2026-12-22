"""Saved design options and read-only links."""
import json

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services import storage
from tests.test_buildings import house

client = TestClient(app)


@pytest.fixture()
def project():
    pid = client.post("/api/projects", json={"name": "Presentation test"}).json()["id"]
    plan = json.loads(house().model_dump_json())
    assert client.post(f"/api/architecture/{pid}/update", json={"iar": plan}).status_code == 200
    assert client.post(f"/api/generate-3d/{pid}").status_code == 200
    yield pid
    client.delete(f"/api/projects/{pid}")
    assert not storage.project_dir(pid).exists()


def _customize(pid, **changes):
    custom = client.get(f"/api/model/{pid}").json()["customization"]
    custom.update(changes)
    assert client.post(f"/api/architecture/{pid}/update", json={"customization": custom}).status_code == 200


def test_an_option_keeps_the_design_and_can_be_used_again(project):
    base = f"/api/projects/{project}/options"
    _customize(project, roof_color="#112233")
    option = client.post(base, json={"name": "  Hip roof "}).json()
    assert option["name"] == "Hip roof"

    # Change the plan and the colours afterwards
    plan = json.loads(house(roof="flat").model_dump_json())
    client.post(f"/api/architecture/{project}/update", json={"iar": plan})
    client.post(f"/api/generate-3d/{project}")
    _customize(project, roof_color="#aabbcc")

    kept = client.get(f"{base}/{option['id']}/model").json()
    now = client.get(f"{base}/current/model").json()
    assert (kept["customization"]["roof_color"], now["customization"]["roof_color"]) == ("#112233", "#aabbcc")
    assert (kept["scene"]["roof"]["type"], now["scene"]["roof"]["type"]) == ("hip", "flat")
    assert kept["floors"] == 2 and len(kept["rooms"]) == 5

    used = client.post(f"{base}/{option['id']}/apply")
    assert used.status_code == 200 and used.json()["iar"]["config"]["roof_type"] == "hip"
    # The design that was replaced is still there as an earlier version
    versions = client.get(f"/api/architecture/{project}/versions").json()["versions"]
    earlier = client.get(f"{base}/{versions[0]['id']}/model").json()
    assert earlier["scene"]["roof"]["type"] == "flat"

    assert client.delete(f"{base}/{option['id']}").status_code == 200
    assert client.get(base).json()["options"] == []
    assert client.post(f"{base}/{option['id']}/apply").status_code == 404


def test_options_are_limited_and_checked(project):
    base = f"/api/projects/{project}/options"
    assert client.post(base, json={"name": "   "}).status_code == 400
    for n in range(storage.MAX_OPTIONS):
        assert client.post(base, json={"name": f"Option {n}"}).status_code == 200
    assert client.post(base, json={"name": "One more"}).status_code == 409
    for bad in ("opt_00000000", "..%2Fproject", "nothing"):
        assert client.get(f"{base}/{bad}/model").status_code == 404
        assert client.delete(f"{base}/{bad}").status_code == 404


def test_visitors_see_the_model_and_nothing_else(project):
    _customize(project, cost_rates={"doors": 1234.5}, currency="INR")
    share = client.post(f"/api/projects/{project}/share").json()["share"]
    assert len(share["token"]) >= 20
    # Asking again gives the same link
    assert client.post(f"/api/projects/{project}/share").json()["share"]["token"] == share["token"]

    answer = client.get(f"/api/shared/{share['token']}")
    assert answer.status_code == 200
    assert set(answer.json()) == {"name", "updated_at", "scene", "customization", "units", "scale_source"}
    for private in (project, "1234.5", "INR", "wall_id", "image_size"):
        assert private not in answer.text

    client.delete(f"/api/projects/{project}/share")
    assert client.get(f"/api/shared/{share['token']}").status_code == 404
    for bad in ("", "x", "..", "a" * 32):
        assert client.get(f"/api/shared/{bad}").status_code == 404


def test_sharing_needs_a_model():
    pid = client.post("/api/projects", json={"name": "Empty"}).json()["id"]
    try:
        assert client.post(f"/api/projects/{pid}/share").status_code == 409
        assert client.post(f"/api/projects/{pid}/options", json={"name": "A"}).status_code == 400
    finally:
        client.delete(f"/api/projects/{pid}")


def test_other_websites_cannot_use_the_api():
    ours = client.get("/api/health", headers={"origin": "http://localhost:3000"})
    assert ours.headers["access-control-allow-origin"] == "http://localhost:3000"
    for origin in ("https://example.com", "http://localhost.example.com"):
        assert "access-control-allow-origin" not in client.get("/api/health", headers={"origin": origin}).headers
        asked = client.options("/api/projects/x", headers={"origin": origin, "access-control-request-method": "DELETE"})
        assert asked.status_code == 400
