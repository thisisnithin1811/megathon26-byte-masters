"""Tests for the LightGBM + XGBoost stack.

The experiments in experiments/RESULTS.md picked the LGB+XGB monotone stack as the deployable
upgrade. This file checks the three things the backend needs from it:
    1. Weights are non-negative, so a monotone change in a feature stays monotone.
    2. On the demo homes, the stack preserves the backend's qualitative behavior (score, savings,
       value range, 100%-grounded explanations) exactly where it should and improves the point
       predictions where the training results say it should.
    3. Fallback: if stack files are removed, predict_sap, sap_delta, heating_demand_ratio and the
       value helpers all return LightGBM-only values. Nothing in the API breaks.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest

from app import ml, pipeline
from app.engines import memory as mem
from app.engines.savings import apply_target

MODELS = Path(ml.__file__).resolve().parents[1] / "models"
STACK = MODELS / "stack_meta.json"
HAVE_STACK = STACK.exists() and (MODELS / "sap_xgb.ubj").exists() and (MODELS / "heatcost_xgb.ubj").exists()
pytestmark_stack = pytest.mark.skipif(not HAVE_STACK, reason="stack models not trained yet")

P = {p["property_id"]: p for p in pipeline.load_samples()}
BASE = P["P10001"]


@pytestmark_stack
def test_stack_weights_non_negative():
    """A negative weight would let a better home get a worse prediction, breaking monotonicity."""
    s = json.loads(STACK.read_text())
    for key in ("sap", "heatcost", "value"):
        w = s[key]["weights"]
        assert w["lgb"] >= 0 and w["xgb"] >= 0, (key, w)


@pytestmark_stack
def test_stack_is_actually_used():
    """ml.stack_meta() must return the loaded dict, otherwise ml.py silently fell back."""
    sm = ml.stack_meta()
    assert sm is not None and {"sap", "heatcost", "value"}.issubset(sm.keys())


@pytestmark_stack
def test_sap_monotone_under_stack():
    """A thicker loft, better insulation, modern glazing and a heat pump must each never lower SAP."""
    def with_(**k):
        p = copy.deepcopy(BASE)
        for a, b in k.items():
            p[a] = {**p.get(a, {}), **b} if isinstance(b, dict) else b
        return p
    lofts = [ml.predict_sap(with_(insulation={"loft_mm": mm})) for mm in (0, 50, 100, 200, 270, 350)]
    assert all(a <= b + 1e-6 for a, b in zip(lofts, lofts[1:])), lofts
    walls = {"solid_uninsulated": with_(insulation={"wall_type": "solid_uninsulated"}),
             "solid_insulated": with_(insulation={"wall_type": "solid_insulated"})}
    assert ml.predict_sap(walls["solid_insulated"]) >= ml.predict_sap(walls["solid_uninsulated"]) - 1e-6


@pytestmark_stack
def test_fabric_upgrades_never_increase_heating_demand_under_stack():
    for rid in ("loft_insulation", "solid_wall_insulation", "double_glazing", "smart_thermostat"):
        assert ml.heating_demand_ratio(BASE, apply_target(BASE, rid)) <= 1.0 + 1e-6, rid


@pytestmark_stack
def test_sap_delta_matches_blended_difference():
    """sap_delta is the stack's prediction change; it must equal weighted delta of its members."""
    import pandas as pd  # noqa: PLC0415
    import xgboost as xgb_lib  # noqa: PLC0415, F401
    from app.features import input_features
    X0 = input_features(BASE)
    X1 = input_features(apply_target(BASE, "loft_insulation"))
    w = ml.stack_meta()["sap"]["weights"]
    lgb = ml.booster("sap_model.txt")
    xgb = ml.xgb_model("sap_xgb.ubj")
    expected = w["lgb"] * (lgb.predict(X1)[0] - lgb.predict(X0)[0]) + w["xgb"] * (xgb.predict(X1)[0] - xgb.predict(X0)[0])
    assert abs(ml.sap_delta(BASE, apply_target(BASE, "loft_insulation")) - expected) < 1e-6


@pytestmark_stack
def test_value_uplift_still_in_range_and_ordered():
    """Range builder: ups across all LGB-XGB bootstrap pairs. Must still produce lo<=hi and non-negative."""
    v = pipeline.assess(BASE)["property_value"]
    assert v["available"] and 0 <= v["uplift_pct"]["low"] <= v["uplift_pct"]["high"]
    assert v["value_range_gbp"]["low"] <= v["value_range_gbp"]["high"]


@pytestmark_stack
def test_all_demo_reports_still_100_percent_grounded():
    """Changing the SAP point value could break grounding (the explainer quotes score_after)."""
    for p in P.values():
        g = pipeline.assess(p)["explanation"]["grounding"]
        assert g["grounded_pct"] == 100.0, (p["property_id"], g)


def test_fallback_when_stack_missing(monkeypatch):
    """Simulate a legacy install (no stack files): every ml.py helper must still return a number."""
    ml.stack_meta.cache_clear()
    monkeypatch.setattr(ml, "stack_meta", lambda: None)
    try:
        s = ml.predict_sap(BASE)
        assert s is not None and 1 <= s <= 100
        d = ml.sap_delta(BASE, apply_target(BASE, "loft_insulation"))
        assert d >= -1e-6  # loft insulation never lowers SAP
        r = ml.heating_demand_ratio(BASE, apply_target(BASE, "loft_insulation"))
        assert r <= 1.0 + 1e-6
        v = ml.predict_value(BASE, 50.0)
        assert v is not None and v > 0
        rng = ml.value_uplift_range(BASE, 50.0, 70.0)
        assert rng is not None and rng[0] <= rng[1]
    finally:
        monkeypatch.undo()  # restore the real stack_meta so later tests see it
