"""Budget-aware multi-objective package optimiser (engines/optimise.py)."""
import copy

import pytest

from app import ml, pipeline
from app.engines import optimise as opt
from app.engines.savings import apply_target, initial_state, saving, simulate


@pytest.fixture(scope="module")
def home():
    return pipeline.load_samples()[0]  # 1950s semi: six feasible upgrades incl. heat pump and solar


@pytest.fixture(scope="module")
def report(home):
    return pipeline.assess(home, use_llm=False)


def test_exhaustive_search_covers_every_package(report):
    n = len(report["recommendations"])
    o = report["packages"]
    assert o["method"] == "exhaustive"
    assert o["evaluated"] == 2 ** n - 1
    assert len(o["frontier"]) == 2 ** n - 1
    assert len({p["id"] for p in o["frontier"]}) == 2 ** n - 1


def test_package_savings_match_the_sequential_engine(home, report):
    """Batched, prefix-shared search gives the same per-fuel numbers as simulating the package directly."""
    state0 = initial_state(home, pipeline._baseline_energy(home))
    for p in report["packages"]["packages"][:5]:
        direct = saving(state0, simulate(state0, p["retrofits"]))
        for k in ("electricity_kwh", "gas_kwh", "total_kwh"):
            assert p["savings"][k] == pytest.approx(direct[k], abs=0.2)


def test_full_plan_package_equals_report_plan(report):
    o = report["packages"]
    full = next(p for p in o["frontier"] if p["id"] == "+".join(report["package"]["retrofits"]))
    assert full["kwh"] == pytest.approx(report["package"]["savings"]["total_kwh"], abs=0.2)


def test_interactions_are_reported(report):
    p = next(x for x in report["packages"]["packages"] if "heat_pump" in x["retrofits"] and "loft_insulation" in x["retrofits"])
    single = {r["retrofit_id"]: r["individual_saving"]["total_kwh"] for r in report["recommendations"]}
    assert p["interaction_adjustment_kwh"] == pytest.approx(p["savings"]["total_kwh"] - sum(single[r] for r in p["retrofits"]), abs=0.5)
    assert p["interaction_adjustment_kwh"] < 0  # insulation and a heat pump overlap


def test_pareto_flags_are_correct(home):
    r = pipeline.assess(home, use_llm=False, budget_gbp=1e9)
    rows = r["packages"]["packages"]
    for a in rows:
        dominated = any(opt._dominates(b, a) for b in rows if b is not a)
        if a["pareto"]:
            assert not dominated


def test_picks_maximise_their_objective(report):
    o = report["packages"]
    rows = {p["id"]: p for p in o["packages"]}
    pts = o["frontier"]
    assert rows[o["picks"]["max_energy"]]["savings"]["total_kwh"] == max(p["kwh"] for p in pts)
    best = rows[o["picks"]["best_value"]]
    assert best["savings_per_pound"] == max(p["savings_per_pound"] or -1 for p in rows.values())
    # a cheap package beats the full plan on savings per pound
    full = rows["+".join(report["package"]["retrofits"])]
    assert best["cost"]["mid"] < full["cost"]["mid"] and best["savings_per_pound"] > full["savings_per_pound"]


def test_budget_drives_the_plan(home):
    r = pipeline.assess(home, use_llm=False, budget_gbp=5000)
    o = r["packages"]
    assert all(p["cost"]["mid"] <= 5000 for p in o["packages"])
    rec = next(p for p in o["packages"] if p["id"] == o["picks"]["recommended"])
    assert r["package"]["retrofits"] == rec["retrofits"]
    assert "£5,000" in r["package"]["basis"]
    assert r["package"]["savings"]["total_kwh"] == pytest.approx(rec["savings"]["total_kwh"], abs=0.2)
    assert o["within_budget"] < o["evaluated"]


def test_budget_too_small_gives_empty_plan(home):
    r = pipeline.assess(home, use_llm=False, budget_gbp=50)
    assert r["package"]["retrofits"] == []
    assert r["score_after"]["score"] == r["green_home_score"]["score"]
    assert "No package fits" in r["packages"]["note"]


def test_saved_budget_from_memory_is_used(home):
    p = copy.deepcopy(home)
    p["constraints"] = {**(p.get("constraints") or {}), "budget_gbp": 1000}
    r = pipeline.assess(p, use_llm=False)
    assert r["packages"]["budget_source"] == "your saved budget"
    assert opt.package_cost(r["package"]["retrofits"], p.get("region"), True)["mid"] <= 1000


def test_grants_net_off_heat_pump_cost_by_region():
    eng = opt.package_cost(["heat_pump"], "North West", True)
    sco = opt.package_cost(["heat_pump"], "Scotland", True)
    off = opt.package_cost(["heat_pump"], "North West", False)
    assert eng["grant_gbp"] == 7500 and eng["mid"] == off["mid"] - 7500
    assert sco["grant_gbp"] == 0 and sco["mid"] == off["mid"]


def test_min_suitability_filters_measures(home):
    r = pipeline.assess(home, use_llm=False, min_suitability="High")
    high = {x["retrofit_id"] for x in r["recommendations"] if x["suitability"] == "High"}
    assert all(set(p["retrofits"]) <= high for p in r["packages"]["packages"])


def test_whatif_and_portfolio_skip_the_search(home):
    assert pipeline.assess(home, scenario=["loft_insulation"], use_llm=False)["packages"] is None
    assert pipeline.assess(home, use_llm=False, optimise_packages=False)["packages"] is None


@pytest.mark.skipif(not ml.available(), reason="models not available")
def test_batched_model_calls_equal_single_calls(home):
    p1 = apply_target(home, "loft_insulation")
    p2 = apply_target(home, "double_glazing")
    batch = ml.heating_demand_ratios([(home, p1), (home, p2)])
    assert batch == pytest.approx([ml.heating_demand_ratio(home, p1), ml.heating_demand_ratio(home, p2)], rel=1e-6)
    assert ml.sap_deltas(home, [p1, p2]) == pytest.approx([ml.sap_delta(home, p1), ml.sap_delta(home, p2)], rel=1e-6)


def test_chat_tool_ranks_packages_within_budget(home):
    from app.engines import chat

    class Ctx:
        property_id = home["property_id"]

        def find(self, pid):
            return home
    out = chat._packages(Ctx(), {"budget_gbp": 5000})
    d = out["data"]
    assert d["budget_gbp"] == 5000 and d["packages_within_budget"] < d["packages_evaluated"]
    assert all(p["net_cost_gbp"] <= 5000 for p in d["picks"].values())
    assert out["tables"][0]["rows"]
