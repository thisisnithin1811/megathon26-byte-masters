"""My home: ownership, retrofit tracking, engine-computed 'now' state, green points, leaderboards."""
import json

import pytest
from fastapi.testclient import TestClient

from app import db, pipeline
from app.engines import myhome
from app.main import app

c = TestClient(app)
A = {"X-User-Id": "owner-a"}
B = {"X-User-Id": "owner-b"}


@pytest.fixture(autouse=True)
def local_store(monkeypatch, tmp_path):
    monkeypatch.setattr(db, "LOCAL", tmp_path / "local_store.json")
    monkeypatch.setattr(db, "_SAVED_CACHE", {})
    base = json.loads(json.dumps(pipeline.load_samples()[0]))  # P10001-like home, saved as the user's own
    for uid, pid in (("owner-a", "MY-A1"), ("owner-b", "MY-B1")):
        db.save_property(uid, {**base, "property_id": pid, "customer_id": uid}, f"{uid} home")


def test_owner_sees_dashboard_others_get_404():
    d = c.get("/api/me/homes/MY-A1", headers=A).json()
    assert d["property_id"] == "MY-A1" and d["game"]["points"] == 0 and d["now"] is None
    assert c.get("/api/me/homes/MY-A1", headers=B).status_code == 404
    assert c.get("/api/me/homes/P10001", headers=A).status_code == 404  # demo homes are not "my home"
    assert c.get("/api/me/homes/MY-A1").status_code == 401


def test_apply_retrofit_reruns_engines_and_scores_points():
    d0 = c.get("/api/me/homes/MY-A1", headers=A).json()
    rid = d0["options"][0]["retrofit_id"]
    d1 = c.post("/api/me/homes/MY-A1/retrofits", headers=A,
                json={"retrofit_id": rid, "applied_on": "2026-09-01", "cost_gbp": 400}).json()
    assert d1["now"]["package"]["retrofits"] == [rid]  # 'now' is the engines re-run with the applied set
    g = d1["game"]
    expected = 100 + 10 * g["score_gain"] + int(g["carbon_saved_kg"] // 10)
    assert g["points"] == expected and g["breakdown"]["retrofits"] == 100
    assert {"first_step"} <= {b["id"] for b in g["badges"]}
    assert next(o for o in d1["options"] if o["retrofit_id"] == rid)["applied"] is True
    assert d1["model"]["applied"][0]["retrofit_id"] == rid
    # persisted: a fresh read sees it
    assert c.get("/api/me/homes/MY-A1", headers=A).json()["applied"][0]["cost_gbp"] == 400


def test_infeasible_or_unknown_retrofit_is_rejected():
    d0 = c.get("/api/me/homes/MY-A1", headers=A).json()
    excluded = d0["baseline"]["excluded_retrofits"]
    if excluded:
        r = c.post("/api/me/homes/MY-A1/retrofits", headers=A, json={"retrofit_id": excluded[0]["retrofit_id"]})
        assert r.status_code == 422 and "does not suit" in r.json()["detail"]
    assert c.post("/api/me/homes/MY-A1/retrofits", headers=A, json={"retrofit_id": "jetpack"}).status_code == 422
    assert c.post("/api/me/homes/MY-A1/retrofits", headers=B, json={"retrofit_id": "solar_pv"}).status_code == 404


def test_undo_removes_retrofit_and_points():
    rid = c.get("/api/me/homes/MY-A1", headers=A).json()["options"][0]["retrofit_id"]
    c.post("/api/me/homes/MY-A1/retrofits", headers=A, json={"retrofit_id": rid})
    d = c.delete(f"/api/me/homes/MY-A1/retrofits/{rid}", headers=A).json()
    assert d["applied"] == [] and d["game"]["points"] == 0


def test_leaderboard_ranks_and_anonymises_other_users():
    opts = c.get("/api/me/homes/MY-B1", headers=B).json()["options"]
    for o in opts[:2]:
        c.post("/api/me/homes/MY-B1/retrofits", headers=B, json={"retrofit_id": o["retrofit_id"]})
    c.get("/api/me/homes/MY-A1", headers=A)  # registers A's score (0 points)
    lb = c.get("/api/me/leaderboard?property_id=MY-A1", headers=A).json()
    whos = [r["who"] for r in lb["points_board"]]
    assert "You" in whos and myhome.alias("owner-b") in whos and "owner-b" not in json.dumps(lb)
    assert lb["points_board"][0]["who"] == myhome.alias("owner-b")  # B applied retrofits, so ranks first
    assert lb["you"]["points"]["rank"] == 2
    assert any(r["kind"] == "epc" for r in lb["score_board"]) or lb["scope"] != "all"


def test_leftover_copies_of_a_home_never_rank_you_against_yourself():
    # older data: the same customer has a second game-score row for an earlier copy of their home
    db.upsert_game_score({"user_id": "owner-a", "property_id": "MY-A-OLD", "district": None, "region": None,
                          "points": 256, "level": "Sprout", "retrofits_applied": 1, "score_baseline": 28,
                          "score_now": 40, "carbon_saved_kg": 0, "kwh_saved": 0, "badges": []})
    rid = c.get("/api/me/homes/MY-A1", headers=A).json()["options"][0]["retrofit_id"]
    d = c.post("/api/me/homes/MY-A1/retrofits", headers=A, json={"retrofit_id": rid}).json()
    lb = c.get("/api/me/leaderboard?property_id=MY-A1&scope=all", headers=A).json()
    mine = [r for r in lb["points_board"] if r.get("who") in ("You", "Your other home")]
    assert [r["who"] for r in mine] == ["You"]  # one row for you, not one per copy
    assert lb["you"]["points"]["points"] == d["game"]["points"] > 0
    assert lb["you"]["points"]["of"] == len({"owner-a"} | {r["who"] for r in lb["points_board"] if r.get("who") and r["who"] != "You"})


def test_level_thresholds():
    assert myhome.level_of(0)["name"] == "Seedling" and myhome.level_of(100)["name"] == "Sprout"
    assert myhome.level_of(700)["next_name"] is None and myhome.level_of(175)["progress_pct"] == 50.0
    assert [lv["at"] for lv in myhome.level_of(0)["levels"]] == [0, 100, 250, 450, 700]


def test_points_after_undo_reflect_the_remaining_retrofits():
    """Regression: undoing one retrofit must leave the others scored by the engines (not treated as done)."""
    opts = [o["retrofit_id"] for o in c.get("/api/me/homes/MY-A1", headers=A).json()["options"]][:2]
    for rid in opts:
        c.post("/api/me/homes/MY-A1/retrofits", headers=A, json={"retrofit_id": rid})
    d = c.delete(f"/api/me/homes/MY-A1/retrofits/{opts[0]}", headers=A).json()
    assert d["now"]["package"]["retrofits"] == [opts[1]]
    assert d["game"]["points"] > 100 and d["game"]["score_gain"] > 0


def test_competition_ranking_and_window_keep_you_visible():
    rows = [{"who": f"h{i}", "score": s, "you": False} for i, s in enumerate([70, 61, 61, 61, 50] + [40] * 15)]
    rows.append({"who": "You", "score": 30, "you": True})
    ranked = myhome._ranked(rows, "score")
    assert [r["rank"] for r in ranked[:5]] == [1, 2, 2, 2, 5]  # ties share a rank
    win = myhome._window(ranked)
    assert any(r.get("gap") for r in win) and win[-1]["who"] == "You" and len(win) <= myhome.TOP_N + 1 + 3


def test_explicit_sparse_scope_suggests_a_wider_one():
    c.get("/api/me/homes/MY-A1", headers=A)
    lb = c.get("/api/me/leaderboard?property_id=MY-A1&scope=district", headers=A).json()
    assert lb["scope"] == "district" and set(lb["ranks"]) == {"district", "region", "all"}
    if lb["sparse"]["is_sparse"]:
        assert lb["sparse"]["message"] and lb["sparse"]["suggest"] in ("region", "all")
    assert lb["ranks"]["all"]["score"]["of"] >= lb["ranks"]["region"]["score"]["of"] >= lb["ranks"]["district"]["score"]["of"]


def test_digital_twin_simulation_is_engine_only_and_ordered():
    opts = [o["retrofit_id"] for o in c.get("/api/me/homes/MY-A1", headers=A).json()["options"]]
    want = [r for r in ("solar_pv", "heat_pump", "loft_insulation") if r in opts]
    r = c.post("/api/me/homes/MY-A1/simulate", headers=A, json={"retrofits": want + ["jetpack"]}).json()
    assert r["engine"]["llm_used"] is False and r["proposed"] == want
    orders = [next(o["install_order"] for o in r["options"] if o["retrofit_id"] == x) for x in r["plan_order"]]
    assert orders == sorted(orders)  # insulation before heat pump before solar
    assert r["proposed_state"]["score"] >= r["current"]["score"]
    assert r["change"]["emissions_kg_yr"] is not None and r["rejected"][0]["retrofit_id"] == "jetpack"
    assert c.post("/api/me/homes/MY-A1/simulate", headers=B, json={"retrofits": []}).status_code == 404
    empty = c.post("/api/me/homes/MY-A1/simulate", headers=A, json={"retrofits": []}).json()
    assert empty["change"]["score"] == 0 and empty["proposed"] == []


def test_leaderboard_rows_have_no_missing_values():
    c.get("/api/me/homes/MY-A1", headers=A)
    lb = c.get("/api/me/leaderboard?property_id=MY-A1&scope=all", headers=A).json()
    for r in lb["score_board"]:
        if r.get("gap"):
            continue
        assert r["property_type"] and r["classification"] and r["level"] is not None and r["points"] is not None
