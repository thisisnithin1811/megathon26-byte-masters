"""Regression tests for the defects found by the live LLM evaluation (docs/LLM_EVALUATION.md).

Each test pins one defect seen on the hosted app so it cannot come back:
  * conflicting inputs were accepted silently (brief, section 11: "missing or conflicting property data");
  * the LLM wrote "electricity goes up by -4850.7 kWh" and picked the wrong "biggest saving";
  * "gas use falls to zero" was said for homes that use no gas;
  * free-text what-ifs ran the wrong scenario ("loft before a heat pump? both?" ran the whole plan) or were
    refused ("can I get a heat pump?", "triple glazing and a wind turbine").
No test calls the real Gemini API: the LLM's JSON choice is replaced by a fixed answer.
"""
import copy

from app import pipeline
from app.engines import explain as ex
from app.engines import whatif_parse as wp

P = {p["property_id"]: p for p in pipeline.load_samples()}
PLAN = ["loft_insulation", "solid_wall_insulation", "double_glazing", "smart_thermostat", "heat_pump", "solar_pv"]


def _home(**changes):
    h = copy.deepcopy(P["P10001"])
    for k, v in changes.items():
        h[k] = v
    return h


# ---- conflicting data ----------------------------------------------------------------------------
def test_band_and_sap_that_disagree_are_flagged():
    r = pipeline.assess(_home(energy_rating={"band": "A", "sap_score": 25}))
    assert any(w.startswith("Conflicting rating") for w in r["data_quality"]["warnings"])


def test_heat_pump_with_gas_fuel_is_flagged():
    r = pipeline.assess(_home(heating={"system": "heat_pump", "fuel": "gas"}))
    ws = " ".join(r["data_quality"]["warnings"])
    assert "Conflicting heating details" in ws and "Gas use is recorded" in ws


def test_gas_heating_with_zero_gas_readings_is_flagged():
    h = _home()
    h["energy_usage"] = [{**m, "gas_kwh": 0.0} for m in h["energy_usage"]]
    r = pipeline.assess(h)
    assert any("No gas use is recorded" in w for w in r["data_quality"]["warnings"])


def test_consistent_demo_homes_raise_no_conflict_warning():
    for pid in ("P10001", "P10002", "P10003", "P10005", "P10006", "P10007", "P10008"):
        ws = pipeline.assess(P[pid], use_llm=False)["data_quality"]["warnings"]
        assert not any(w.startswith(("Conflicting", "No gas use is recorded", "Gas use is recorded")) for w in ws), pid


# ---- facts given to the LLM -----------------------------------------------------------------------
def test_facts_give_sign_free_wording_and_the_biggest_saving():
    r = pipeline.assess(P["P10001"], scenario=["heat_pump"], use_llm=False)
    f = ex.facts(r, None)
    words = f["plan"]["change_in_words"]
    assert words["electricity"].startswith("rises by") and "-" not in words["electricity"]
    assert words["gas"].startswith("falls by")
    assert f["largest_total_saving_on_its_own"]["name"] == "Air source heat pump"
    assert "total_reduction_t_co2e_yr" in f["carbon"]
    # every number in the wording is a number of the report, so the number checker accepts it
    assert ex.verify_numbers(words["electricity"], r)["grounded_pct"] == 100.0


def test_heat_pump_reason_matches_the_fuel():
    gas = pipeline.assess(P["P10001"], use_llm=False)
    elec = pipeline.assess(P["P10008"], use_llm=False)  # storage heaters, no gas
    reason = lambda r: next(x["reason"] for x in r["recommendations"] if x["retrofit_id"] == "heat_pump")
    assert "Gas use falls to zero" in reason(gas)
    assert "Gas use falls to zero" not in reason(elec)


def test_unknown_fuel_is_not_called_outside_the_model():
    r = pipeline.assess({"property_id": "X", "property_type": "flat"}, use_llm=False)
    hp = next(x for x in r["excluded_retrofits"] if x["retrofit_id"] == "heat_pump")
    assert hp["reason"].startswith("Heating fuel unknown")


# ---- what-if parsing --------------------------------------------------------------------------------
def _llm_says(monkeypatch, mode, ids):
    monkeypatch.setattr(wp.gemini, "enabled", lambda: True)
    monkeypatch.setattr(wp.gemini, "generate",
                        lambda *a, **k: ('{"mode": "%s", "retrofit_ids": %s}' % (mode, str(ids).replace("'", '"')), "gemini-test", 5))


def test_two_named_upgrades_are_not_read_as_the_whole_plan(monkeypatch):
    _llm_says(monkeypatch, "all", ["loft_insulation", "heat_pump"])
    r = wp.parse("Should I insulate the loft before getting a heat pump? What changes if I do both?", PLAN, PLAN)
    assert r["scenario"] == ["loft_insulation", "heat_pump"]


def test_add_upgrades_already_in_the_plan_means_only_those(monkeypatch):
    _llm_says(monkeypatch, "add", ["solar_pv", "double_glazing"])
    assert wp.parse("What if I add solar panels and double glazing?", PLAN, PLAN)["scenario"] == ["solar_pv", "double_glazing"]
    _llm_says(monkeypatch, "add", ["solar_pv"])  # "also" keeps the plan
    assert wp.parse("What if I also add solar panels?", PLAN, PLAN)["scenario"] == PLAN


def test_feasibility_question_is_a_whatif(monkeypatch):
    _llm_says(monkeypatch, "none", [])
    r = wp.parse("Can I get a heat pump for my flat?", [], ["heat_pump"])
    assert r["understood"] and r["scenario"] == ["heat_pump"]


def test_upgrades_outside_the_catalogue_are_named_not_invented(monkeypatch):
    _llm_says(monkeypatch, "none", [])
    r = wp.parse("What if I fit triple glazing and a wind turbine?", PLAN, PLAN)
    assert r["scenario"] == ["double_glazing"]
    assert any("wind turbine is not in our catalogue" in n for n in r["notes"])
    assert any("Triple glazing" in n and "double glazing was modelled instead" in n for n in r["notes"])
    _llm_says(monkeypatch, "none", [])
    only = wp.parse("What if I add a wind turbine?", PLAN, PLAN)
    assert not only["understood"] and "wind turbine" in only["message"]


def test_parser_notes_reach_the_report():
    r = pipeline.assess(P["P10003"], scenario=["double_glazing"], use_llm=False,
                        scenario_notes=["A wind turbine is not in our catalogue, so it was not modelled."])
    assert r["data_quality"]["scenario_notes"][0].startswith("A wind turbine")
