"""Runtime pieces added for deployment: pure-Python LightGBM, what-if parsing, identity guard, lazy DB groups."""
import csv
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import db, pipeline
from app.engines import whatif_parse
from app.lgbm_lite import Booster
from app.main import app

ROOT = Path(__file__).resolve().parents[1]
c = TestClient(app)


def test_lgbm_lite_reproduces_saved_lightgbm_pipeline_outputs(monkeypatch):
    """reports/test_predictions_pipeline.csv was written with LightGBM only (before the XGB stack); with the
    stack switched off, the pipeline (native LightGBM or the pure-Python walker) must reproduce it."""
    from app import ml

    monkeypatch.setenv("DISABLE_XGB_STACK", "1")
    ml.stack_meta.cache_clear()
    monkeypatch.setattr(ml, "stack_meta", ml.stack_meta)  # restored (and cache cleared) by the fixture below
    props = {p["property_id"]: p for p in pipeline.load_samples()}
    rows = [r for r in csv.DictReader(open(ROOT / "reports" / "test_predictions_pipeline.csv")) if r["property_id"] in props][:15]
    assert rows
    for r in rows:
        rep = pipeline.assess(props[r["property_id"]], use_llm=False)
        assert rep["green_home_score"]["score"] == int(r["score"])
        if r["sap_after"]:
            assert rep["score_after"]["sap_after"] == pytest.approx(float(r["sap_after"]), abs=0.11)
        if r["value_uplift_high_pct"] and rep["property_value"]["uplift_pct"]:
            assert rep["property_value"]["uplift_pct"]["high"] == pytest.approx(float(r["value_uplift_high_pct"]), abs=0.11)
    monkeypatch.delenv("DISABLE_XGB_STACK")
    ml.stack_meta.cache_clear()


def test_lgbm_lite_binary_outputs_are_probabilities():
    import pandas as pd

    from app.features import input_features

    b = Booster(str(ROOT / "models" / "feasibility_solar_pv.txt"))
    p = b.predict(input_features(pipeline.load_samples()[0]))
    assert 0.0 <= p[0] <= 1.0


@pytest.mark.parametrize("q,mode,ids", [
    ("What if I only add solar panels?", "only", ["solar_pv"]),
    ("What if I skip the heat pump?", "remove", ["heat_pump"]),
    ("What if I also get double glazing?", "add", ["double_glazing"]),
    ("what about insulation", "only", ["loft_insulation", "cavity_wall_insulation", "solid_wall_insulation"]),
])
def test_keyword_whatif_parser(q, mode, ids):
    out = whatif_parse.parse(q, current_plan=["loft_insulation", "heat_pump", "solar_pv"],
                             feasible=["loft_insulation", "heat_pump", "solar_pv", "double_glazing"])
    assert out["parser"] == "keywords" and out["mode"] == mode and out["retrofit_ids"] == ids
    if mode == "remove":
        assert "heat_pump" not in out["scenario"] and "solar_pv" in out["scenario"]


def test_whatif_from_question_reruns_engines():
    from app.engines import memory as mem

    mem._CACHE.clear()  # other tests write memory for the demo customer through a temporary store
    r = c.post("/api/whatif", json={"property_id": "P10001", "question": "What if I only add solar panels?"})
    assert r.status_code == 200
    body = r.json()
    assert body["scenario"]["scenario"] == ["solar_pv"] and body["package"]["retrofits"] == ["solar_pv"]
    assert body["explanation"]["grounding"]["grounded_pct"] == 100.0


@pytest.mark.parametrize("q", ["ok", "hello", "thanks!", "How much does solar cost?", "why is my score low?"])
def test_whatif_box_refuses_anything_that_is_not_a_whatif(q):
    r = c.post("/api/whatif", json={"property_id": "P10001", "question": q})
    assert r.status_code == 422 and r.json()["detail"] == whatif_parse.NOT_A_WHATIF


def test_suggested_whatif_questions_are_all_accepted():
    for q in whatif_parse.suggest_questions(["loft_insulation", "cavity_wall_insulation", "smart_thermostat", "heat_pump", "solar_pv"]):
        assert whatif_parse.is_whatif_text(q), q


def test_identity_header_requires_internal_key(monkeypatch):
    monkeypatch.setenv("INTERNAL_API_KEY", "secret")
    assert c.get("/api/me/memory", headers={"X-User-Id": "u1"}).status_code == 401
    assert c.get("/api/me/memory", headers={"X-User-Id": "u1", "X-Internal-Key": "wrong"}).status_code == 401


def test_table_groups_are_declared_lazily():
    assert set(db.GROUPS) == {"ops", "app", "engine", "mem", "llm", "home"}
    assert db._tables("mem") == ["mem.customer_memory", "mem.events"]
    if not db.DB.enabled:
        assert db.DB.ensure("engine") is False  # no DATABASE_URL: nothing is created, app falls back to JSON


class _Resp:
    def __init__(self, status, payload):
        self.status_code, self._p = status, payload
        self.text = str(payload)

    def json(self):
        return self._p


def _ok(text):
    return _Resp(200, {"candidates": [{"content": {"parts": [{"text": "thinking...", "thought": True}, {"text": text}]},
                                       "finishReason": "STOP"}]})


def test_gemini_client_parses_text_and_falls_back_on_unknown_model(monkeypatch):
    from app.engines import gemini

    calls = []

    def fake_post(url, headers, json, timeout):
        calls.append(url)
        assert headers["x-goog-api-key"] == "k" and json["systemInstruction"]["parts"][0]["text"] == "SYS"
        return _Resp(404, {"error": "not found"}) if "retired-model" in url else _ok("Hello.")

    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.setenv("GEMINI_MODEL", "retired-model")
    monkeypatch.setattr(gemini.httpx, "post", fake_post)
    text, model, _ = gemini.generate("SYS", "user")
    assert text == "Hello." and model != "retired-model" and len(calls) == 2  # thought parts are dropped


def test_gemini_explanation_with_invented_number_is_rejected(monkeypatch):
    from app.engines import gemini

    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.delenv("LLM_DISABLED", raising=False)
    monkeypatch.setattr(gemini.httpx, "post", lambda *a, **k: _ok("You will save 123456 kWh."))
    r = pipeline.assess(pipeline.load_samples()[0])
    assert r["explanation"]["generator"] == "template" and len(r["explanation"]["attempts"]) == 2


def test_gemini_whatif_parse_uses_constrained_ids(monkeypatch):
    from app.engines import gemini

    def fake_post(url, headers, json, timeout):
        assert json["generationConfig"]["responseMimeType"] == "application/json"
        return _ok('{"mode": "only", "retrofit_ids": ["heat_pump", "not_a_real_id"]}')

    monkeypatch.setenv("GEMINI_API_KEY", "k")
    monkeypatch.delenv("LLM_DISABLED", raising=False)
    monkeypatch.setattr(gemini.httpx, "post", fake_post)
    out = whatif_parse.parse("could I swap my boiler for something greener?", ["loft_insulation"], ["loft_insulation", "heat_pump"])
    assert out["parser"] == "llm" and out["scenario"] == ["heat_pump"]  # invented ids are dropped


def test_customer_memory_by_id_requires_internal_key(monkeypatch):
    monkeypatch.setenv("INTERNAL_API_KEY", "secret")
    assert c.get("/api/memory/C10001").status_code == 403
    assert c.get("/api/memory/C10001", headers={"X-Internal-Key": "secret"}).status_code == 200


def test_vercel_writes_go_to_tmp_and_run_inline(monkeypatch):
    import importlib

    from app.engines import memory as mem

    monkeypatch.setenv("VERCEL", "1")
    try:
        assert str(importlib.reload(db).LOCAL).replace("\\", "/").startswith("/tmp")
        assert str(importlib.reload(mem).STORE).replace("\\", "/").startswith("/tmp")
        ran = []
        db.DB.submit(ran.append, 1)
        assert ran == [1]  # inline, not on a background thread
    finally:
        monkeypatch.delenv("VERCEL")
        importlib.reload(db)
        importlib.reload(mem)


def test_public_backend_on_vercel_fails_closed_without_internal_key(monkeypatch):
    """With /api/* public on Vercel, a missing INTERNAL_API_KEY must not mean 'trust every caller'."""
    monkeypatch.setenv("VERCEL", "1")
    monkeypatch.delenv("INTERNAL_API_KEY", raising=False)
    assert c.get("/api/me/memory", headers={"X-User-Id": "u1"}).status_code == 401
    assert c.get("/api/memory/C10001").status_code == 403
    assert c.get("/api/db/status").status_code == 403
    assert c.get("/api/health").status_code == 200  # anonymous, user-free endpoints stay public
