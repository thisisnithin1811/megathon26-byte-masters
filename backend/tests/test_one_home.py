"""One My home per customer; the assistants only ever see that home."""
import pytest
from fastapi.testclient import TestClient

from app import db, pipeline
from app.engines import chat as chat_engine
from app.main import _chat_ctx, app

c = TestClient(app)
U = {"X-User-Id": "one-home-user"}


@pytest.fixture(autouse=True)
def store(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "LOCAL", tmp_path / "local_store.json")
    monkeypatch.setattr(db, "_SAVED_CACHE", {})


def _home(pid):
    return {**pipeline.load_samples()[0], "property_id": pid}


def test_second_home_is_rejected_but_editing_the_first_works():
    assert c.post("/api/assess?save=true&label=Mine", headers=U, json=_home("MY-1")).status_code == 200
    r = c.post("/api/assess?save=true&label=Another", headers=U, json=_home("MY-2"))
    assert r.status_code == 409 and "already have a home" in r.json()["detail"]
    assert c.post("/api/assess?save=true&label=Renamed", headers=U, json={**_home("MY-1"), "floor_area_m2": 95}).status_code == 200
    homes = c.get("/api/me/homes", headers=U).json()
    assert [h["property_id"] for h in homes] == ["MY-1"] and homes[0]["label"] == "Renamed"


def test_assistant_context_is_my_home_even_when_an_example_is_open():
    db.save_property("one-home-user", _home("MY-1"), "Mine")
    ctx = _chat_ctx("one-home-user", None, "P10002")  # an example home id sent by the page
    assert ctx.property_id == "MY-1"
    out = chat_engine.call_tool("get_home_report", {"property_id": "P10002"}, ctx)
    assert "error" in out["data"]  # tools cannot open example homes
    assert chat_engine._context(ctx)["my_home"]["id"] == "MY-1"


def test_no_home_yet_means_no_home_context():
    ctx = _chat_ctx("one-home-user", None, "P10001")
    assert ctx.property_id is None and "not added their home" in chat_engine._context(ctx)["my_home"]["status"]


def test_prune_keeps_the_home_with_most_progress():
    data = db._local_load()  # old data: three homes saved before the one-home rule existed (newest first)
    data["saved_properties"]["one-home-user"] = [{**_home(pid), "display_name": pid} for pid in ("MY-C", "MY-B", "MY-A")]
    db._local_save(data)
    db.upsert_game_score({"user_id": "one-home-user", "property_id": "MY-B", "points": 256, "level": "Sprout",
                          "retrofits_applied": 1, "badges": []})
    assert db.my_home("one-home-user")["property_id"] == "MY-B"  # most progress wins over most recent
    gone = db.prune_to_one_home("one-home-user")
    assert sorted(gone) == ["MY-A", "MY-C"]
    assert [h["property_id"] for h in db.list_saved_properties("one-home-user")] == ["MY-B"]
