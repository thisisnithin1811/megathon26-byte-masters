"""Scenario tests mirroring what the organisers say they may test (PS2 brief, Section 11)."""
from app import pipeline

P = {p["property_id"]: p for p in pipeline.load_samples()}


def test_heat_pump_raises_electricity_shown_as_negative_saving():
    r = pipeline.assess(P["P10001"], scenario=["heat_pump"])
    s = r["package"]["savings"]
    assert s["electricity_kwh"] < 0 < s["gas_kwh"]


def test_package_is_not_simple_sum():
    r = pipeline.assess(P["P10001"])
    assert r["package"]["interaction_adjustment_kwh"] != 0


def test_infeasible_retrofit_rejected_in_whatif():
    r = pipeline.assess(P["P10002"], scenario=["solar_pv", "heat_pump"])  # flat, no outdoor space
    assert r["package"]["retrofits"] == []
    assert len(r["data_quality"]["scenario_notes"]) == 2


def test_missing_months_scaled_and_flagged():
    r = pipeline.assess(P["P10004"])
    assert r["data_quality"]["months_available"] == 9
    assert r["data_quality"]["warnings"]
    assert r["green_home_score"]["score_range"]["low"] < r["green_home_score"]["score_range"]["high"]


def test_zero_baseline_improvement_unavailable():
    r = pipeline.assess(P["P10007"])
    assert r["improvement_potential"]["available"] is False


def test_large_home_not_flagged_poor_for_size_alone():
    r = pipeline.assess(P["P10003"])
    assert not r["poor_performance"]["is_poor"]


def test_already_efficient_home_gets_no_upgrades():
    r = pipeline.assess(P["P10006"])
    assert r["recommendations"] == []


def test_insulation_ordered_before_heat_pump():
    ids = [x["retrofit_id"] for x in pipeline.assess(P["P10001"])["recommendations"]]
    assert ids.index("loft_insulation") < ids.index("heat_pump")


def test_explanations_fully_grounded():
    for p in P.values():
        g = pipeline.assess(p)["explanation"]["grounding"]
        assert g["grounded_pct"] == 100.0, (p["property_id"], g)


def test_carbon_per_fuel_formula():
    r = pipeline.assess(P["P10001"])
    c = r["carbon"]
    f = {x["fuel"]: x["kg_co2e_per_kwh"] for x in c["factors"]}
    s = r["package"]["savings"]
    expected = s["electricity_kwh"] * f["electricity"] + s["gas_kwh"] * f["gas"]
    assert abs(c["total_kg_co2e_yr"] - expected) < 0.2
