"""Tests for the trained-model layer and the organiser-style scenarios that depend on it."""
import copy

import pytest

from app import ml, pipeline
from app.engines import explain as ex
from app.engines import memory as mem
from app.engines.savings import apply_target

P = {p["property_id"]: p for p in pipeline.load_samples()}
BASE = P["P10001"]

pytestmark = pytest.mark.skipif(not ml.available(), reason="trained models not present")


def _with(**changes):
    p = copy.deepcopy(BASE)
    for k, v in changes.items():
        p[k] = {**p.get(k, {}), **v} if isinstance(v, dict) else v
    return p


def test_sap_model_monotonic_in_fabric():
    lofts = [ml.predict_sap(_with(insulation={"loft_mm": mm})) for mm in (0, 50, 100, 200, 270, 350)]
    assert all(a <= b + 1e-9 for a, b in zip(lofts, lofts[1:]))
    assert ml.predict_sap(_with(insulation={"wall_type": "solid_insulated"})) >= ml.predict_sap(_with(insulation={"wall_type": "solid_uninsulated"}))
    assert ml.predict_sap(_with(glazing={"type": "double", "glazed_proportion_pct": 100})) >= ml.predict_sap(_with(glazing={"type": "single", "glazed_proportion_pct": 0}))


def test_fabric_upgrades_never_increase_heating_demand():
    for rid in ("loft_insulation", "solid_wall_insulation", "double_glazing", "smart_thermostat"):
        assert ml.heating_demand_ratio(BASE, apply_target(BASE, rid)) <= 1.0 + 1e-9, rid


def test_value_range_is_ordered_and_non_negative():
    v = pipeline.assess(BASE)["property_value"]
    assert v["available"] and 0 <= v["uplift_pct"]["low"] <= v["uplift_pct"]["high"]
    assert v["value_range_gbp"]["low"] <= v["value_range_gbp"]["high"]


def test_no_meter_data_uses_labelled_model_baseline():
    p = copy.deepcopy(BASE)
    p["energy_usage"] = []
    r = pipeline.assess(p)
    assert r["baseline_energy"]["source"] == "modelled"
    assert r["baseline_energy"]["modelled_range_10_90"] is not None
    assert any("typical use" in w for w in r["data_quality"]["warnings"])
    # metered intensity is not available, so that component is estimated (never scored as zero)
    comp = {c["key"]: c for c in r["green_home_score"]["components"]}
    assert comp["consumption_intensity"]["imputed"]


def test_insufficient_information_reports_unavailable():
    r = pipeline.assess({"property_id": "X0", "energy_usage": []})
    assert r["baseline_energy"]["source"] == "unavailable"
    assert r["carbon"]["available"] is False and r["improvement_potential"]["available"] is False
    assert r["property_value"]["available"] is False


def test_whatif_reruns_engines_and_stays_grounded():
    a = pipeline.assess(BASE, scenario=["loft_insulation"], question="What if I only insulate the loft?")
    b = pipeline.assess(BASE, scenario=["loft_insulation", "heat_pump"], question="And with a heat pump?")
    assert a["package"]["savings"] != b["package"]["savings"]
    assert b["package"]["savings"]["electricity_kwh"] < 0
    for r in (a, b):
        assert r["explanation"]["grounding"]["grounded_pct"] == 100.0


def test_llm_answer_with_invented_number_falls_back_to_template(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.delenv("LLM_DISABLED", raising=False)
    monkeypatch.setattr(ex, "_llm_generate", lambda report, q, fb=None: ("You could save 98765 kWh a year.", "gemini-test", 5))
    r = pipeline.assess(BASE)
    assert r["explanation"]["generator"] == "template"
    assert len(r["explanation"]["attempts"]) == 2 and "98765" in r["explanation"]["attempts"][0]["unsupported"]
    assert r["explanation"]["grounding"]["grounded_pct"] == 100.0


def test_grounded_llm_answer_is_used(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test")
    monkeypatch.delenv("LLM_DISABLED", raising=False)
    monkeypatch.setattr(ex, "_llm_generate", lambda report, q, fb=None:
                        (f"Your home scores {report['green_home_score']['score']} out of 100. These are estimates.", "gemini-test", 5))
    r = pipeline.assess(BASE)
    assert r["explanation"]["generator"] == "llm"


def test_memory_rejection_removes_retrofit(tmp_path, monkeypatch):
    monkeypatch.setattr(mem, "STORE", tmp_path / "memory.json")
    before = [x["retrofit_id"] for x in pipeline.assess(BASE)["recommendations"]]
    assert "solar_pv" in before
    mem.update(BASE["customer_id"], {"rejected_retrofits": ["solar_pv"]})
    r = pipeline.assess(BASE)
    assert "solar_pv" not in [x["retrofit_id"] for x in r["recommendations"]]
    assert r["customer_memory"]["effect"]
    mem._CACHE.clear()


def test_listed_building_caps_suitability():
    r = pipeline.assess(P["P10005"])
    s = {x["retrofit_id"]: x["suitability"] for x in r["recommendations"]}
    for rid in ("double_glazing", "solar_pv", "heat_pump", "solid_wall_insulation"):
        if rid in s:
            assert s[rid] == "Low", rid
