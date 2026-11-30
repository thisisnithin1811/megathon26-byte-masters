"""End-to-end pipeline: PropertyInput (dict) -> PropertyReport (dict).

assess(prop)                         -> default report (all feasible retrofits as the package)
assess(prop, scenario=[...])         -> what-if report (ALL engines re-run for the proposed scenario)
assess(prop, budget_gbp=8000)        -> budget-aware report: the plan is the recommended PACKAGE within budget

Every default report also ranks whole packages of the feasible upgrades by several objectives (engines/optimise.py):
cost, electricity and gas saved, CO2e, bill saving, score after and suitability. The saved customer budget
(memory constraint budget_gbp) is used when no budget is passed.

Order: baseline energy -> Green Home Score -> poor-performance flags -> feasibility & suitability ->
per-retrofit and package savings (with interactions) -> carbon -> rating, score and value after ->
explanation (LLM or template, number-checked) -> customer memory effects.
"""
from __future__ import annotations

import copy
import json
import threading
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional

from . import ml
from .engines import memory as mem
from .engines.carbon import carbon_reduction
from .engines.energy import annualise
from .engines.explain import explain
from .engines.optimise import optimise
from .engines.retrofit import ORDER_RATIONALE, assess_feasibility
from .engines.savings import CATALOGUE, apply_all, initial_state, saving, simulate
from .engines.score import compute_score, sap_to_band
from .engines.value import current_sap, sap_after, value_impact

DATA = Path(__file__).resolve().parent / "data"
DISCLAIMER = ("All savings, carbon and value figures are model estimates, not guarantees, advice or valuations. "
              "Built on public UK open data (EPC, NEED, HM Land Registry, DESNZ) and labelled synthetic demo homes; "
              "no real customer data is used.")
METHODS = {"score": "implemented", "annualisation": "implemented", "energy_model": "implemented",
           "feasibility": "implemented", "savings": "implemented", "carbon": "implemented", "value": "implemented",
           "rating_after": "implemented", "explanation_llm": "implemented", "explanation_template": "implemented",
           "memory": "implemented", "seasonal_profiles": "placeholder"}
BENEFIT_HIGH, BENEFIT_LOW = 0.05, 0.01  # share of purchased energy saved by the retrofit on its own
SAP_IMPUTE_HALF_RANGE = 7.0  # ~ 1.28 x test RMSE (5.8 SAP points) of the EPC SAP model: an approximate 80% band

ISSUE_RULES = [
    ("consumption_intensity", 50, "HIGH_ENERGY_INTENSITY", "High energy use per m² for its size"),
    ("insulation", 50, "POOR_INSULATION", "Poor or missing insulation"),
    ("heating_system", 30, "HIGH_CARBON_HEATING", "Old or high-carbon heating system"),
    ("glazing", 40, "POOR_GLAZING", "Single or partial glazing"),
    ("renewables", 1, "NO_RENEWABLES", "No renewable generation"),
    ("energy_efficiency", 55, "LOW_EPC_RATING", "Low EPC rating"),
    ("smart_controls", 50, "BASIC_CONTROLS", "Basic heating controls"),
]


def load_samples() -> List[Dict]:
    out = json.loads((DATA / "sample_properties.json").read_text(encoding="utf-8"))["properties"]
    p = DATA / "portfolio_epc.json"
    if p.exists():
        out += json.loads(p.read_text(encoding="utf-8"))["properties"]
    return out


def _baseline_energy(prop: Dict) -> Dict:
    """Metered baseline when there is enough meter data; otherwise the NEED model's typical use (labelled)."""
    ann = annualise(prop.get("energy_usage", []))
    e, g = ann["electricity_kwh_yr"], ann["gas_kwh_yr"]
    fuel = (prop.get("heating") or {}).get("fuel")
    src, rng = "metered", None
    if e is None or g is None:
        pred = ml.predict_annual_energy(prop) if ml.available() and fuel in ("gas", "electricity", "oil", "lpg") else None
        if pred is not None:
            e = e if e is not None else pred["electricity_kwh_yr"]
            g = g if g is not None else pred["gas_kwh_yr"]
            src = "modelled"
            rng = {"electricity_kwh_yr": pred["electricity_range"], "gas_kwh_yr": pred["gas_range"]}
            ann["warnings"].append("Not enough meter data, so energy use is the typical use of similar homes (NEED model): "
                                   "actual use may differ a lot from this estimate.")
        else:
            src = "unavailable"
            ann["warnings"].append("Not enough meter data or home details to estimate energy use, so savings cannot be estimated.")
    # space heating of the heating fuel
    space, method = None, "not computed"
    if e is not None and g is not None:
        if fuel == "gas":
            if ann["summer_space_heating"]["gas"] is not None and src == "metered":
                space, method = ann["summer_space_heating"]["gas"], "summer baseline (annual - 12 x mean Jun-Aug)"
            else:
                share, why = ml.space_heating_share(prop, "gas") if ml.available() else (0.8, "default")
                space, method = round(g * share, 1), f"share {share:.0%} of gas ({why})"
        elif fuel == "electricity":
            if ann["summer_space_heating"]["electricity"] is not None and src == "metered":
                space, method = ann["summer_space_heating"]["electricity"], "summer baseline (annual - 12 x mean Jun-Aug)"
            elif ml.available():
                nonheat = ml.predict_non_heating_electricity(prop) or 0.0
                share, why = ml.space_heating_share(prop, "electricity")
                space = round(max(0.0, e - nonheat) * share, 1)
                method = (f"(electricity - typical non-heating use of a similar gas-heated home, {nonheat:,.0f} kWh) "
                          f"x space-heating share {share:.0%} ({why})")
        elif fuel in ("oil", "lpg"):
            ann["warnings"].append(f"Heating fuel is {fuel}: it is not metered in our data, so heating savings are not counted.")
    return {"ann": ann, "electricity_kwh_yr": e, "gas_kwh_yr": g, "source": src, "range": rng,
            "space_heating_kwh_yr": space, "space_heating_method": method}


def _score_estimates(prop: Dict) -> Dict:
    """Model estimates for missing score inputs (used with a range, flagged as estimated)."""
    est = {}
    r = prop.get("energy_rating") or {}
    if r.get("sap_score") is None and not r.get("band") and ml.available():
        s = ml.predict_sap(prop)
        if s is not None:
            est["energy_efficiency"] = (round(s, 1), max(0.0, s - SAP_IMPUTE_HALF_RANGE), min(100.0, s + SAP_IMPUTE_HALF_RANGE),
                                        f"SAP about {s:.0f} (band {sap_to_band(s)}) estimated by the EPC model; no EPC supplied")
    return est


def _conflict_warnings(prop: Dict, e: Optional[float], g: Optional[float], source: str) -> List[str]:
    """Inputs that contradict each other (brief, section 11: "missing or conflicting property data").
    They are reported, never silently resolved; the score keeps its documented rule (SAP number wins)."""
    out: List[str] = []
    r = prop.get("energy_rating") or {}
    band, sap = r.get("band"), r.get("sap_score")
    if band and sap is not None and sap_to_band(sap) != band:
        out.append(f"Conflicting rating: band {band} was entered but SAP {sap} is band {sap_to_band(sap)}. "
                   "The score uses the SAP number; please check the certificate.")
    heat = prop.get("heating") or {}
    system, fuel = heat.get("system"), heat.get("fuel")
    if system == "heat_pump" and fuel == "gas":
        out.append("Conflicting heating details: the heating system is a heat pump but the fuel is gas. "
                   "We treat the home as heat-pump heated; please check the heating details.")
    if source == "metered" and system == "heat_pump" and g:
        out.append("Gas use is recorded although the heating is a heat pump; the gas may be for cooking or hot water, "
                   "or the heating details may be wrong.")
    if source == "metered" and g == 0 and e and (fuel == "gas" or (system or "").endswith("gas_boiler")):
        out.append("No gas use is recorded although the home is heated by gas; please check the heating details "
                   "or the gas meter readings.")
    return out


def assess(prop_in: Dict, scenario: Optional[List[str]] = None, question: Optional[str] = None,
           use_llm: bool = True, budget_gbp: Optional[float] = None, optimise_packages: bool = True,
           include_grants: bool = True, min_suitability: str = "Low",
           scenario_notes: Optional[List[str]] = None) -> Dict:
    prop = copy.deepcopy(prop_in)
    for k in ("insulation", "glazing", "renewables", "heating", "constraints", "energy_rating", "current_value"):
        prop[k] = prop.get(k) or {}
    memory = mem.get(prop.get("customer_id"))
    if memory.get("constraints"):
        prop["constraints"] = {**prop["constraints"], **{k: v for k, v in memory["constraints"].items() if v is not None}}
    prop["completed_retrofits"] = (prop.get("completed_retrofits") or []) + memory.get("completed_retrofits", [])
    notes: List[str] = list(scenario_notes or [])  # e.g. upgrades named in a what-if that we cannot model

    # 1. energy baseline -------------------------------------------------------------
    be = _baseline_energy(prop)
    ann = be["ann"]
    e, g, area = be["electricity_kwh_yr"], be["gas_kwh_yr"], prop.get("floor_area_m2")
    ann["warnings"] += _conflict_warnings(prop, e, g, be["source"])
    pv_self = (prop.get("renewables") or {}).get("pv_self_consumed_kwh") or 0.0
    purchased = None if e is None or g is None else round(e + g, 1)
    demand = None if purchased is None else round(purchased + pv_self, 1)
    # the score's intensity component must reflect METERED energy (brief, section 2)
    intensity = round(demand / area, 1) if demand is not None and area and be["source"] == "metered" else None
    imputed_fields = []
    if purchased == 0:
        intensity = None
        ann["warnings"].append("Meter readings are zero for the whole year (the home may be empty), so energy use per m² is not scored.")
    if area is None:
        imputed_fields.append("floor_area_m2")

    # 2. score -------------------------------------------------------------------------
    sc = compute_score(prop, intensity, _score_estimates(prop))
    imputed_fields += sc.pop("imputed_components")
    issues = []
    by_key = {c["key"]: c for c in sc["components"]}
    for key, thr, code, text in ISSUE_RULES:
        c = by_key[key]
        if not c["imputed"] and c["sub_score"] < thr:
            issues.append({"code": code, "text": f"{text}: {c['input_summary']}"})
    issues.sort(key=lambda i: -by_key[next(k for k, _, cd, _ in ISSUE_RULES if cd == i["code"])]["points_lost"])
    is_poor = sc["classification"] in ("Poor", "Very poor")

    # 3. feasibility + recommendations ----------------------------------------------------
    feasible, excluded = assess_feasibility(prop, memory)
    feasible_ids = [f["retrofit_id"] for f in feasible]
    if scenario is not None:
        package_ids = [r for r in dict.fromkeys(scenario) if r in feasible_ids]
        for r in scenario:
            if r not in CATALOGUE:
                notes.append(f"Unknown retrofit '{r}' ignored.")
            elif r not in feasible_ids:
                why = next((x["reason"] for x in excluded if x["retrofit_id"] == r), "not feasible")
                notes.append(f"{CATALOGUE[r]['name']} cannot be added to this scenario: {why}")
    else:
        package_ids = feasible_ids
    package_ids = sorted(package_ids, key=lambda r: CATALOGUE[r]["install_order"])

    state0 = initial_state(prop, be)
    recs = []
    suit_rank = {"High": 0, "Medium": 1, "Low": 2}
    for f in sorted(feasible, key=lambda x: (CATALOGUE[x["retrofit_id"]]["install_order"], suit_rank[x["suitability"]], x["retrofit_id"])):
        rid, cat = f["retrofit_id"], CATALOGUE[f["retrofit_id"]]
        ind = saving(state0, simulate(state0, [rid])) if state0 else {"electricity_kwh": None, "gas_kwh": None, "total_kwh": None}
        suit, reason = f["suitability"], f["reason"]
        if purchased and purchased > 0 and ind["total_kwh"] is not None and not f.get("heritage_capped"):
            share = ind["total_kwh"] / purchased
            if share >= BENEFIT_HIGH and suit == "Low" and f.get("model_probability") is not None:
                suit, reason = "Medium", reason + f" Raised to Medium: on its own it could cut purchased energy by {100 * share:.1f}%."
            elif share < BENEFIT_LOW and suit == "High":
                suit, reason = "Medium", reason + f" Lowered to Medium: on its own it cuts purchased energy by only {100 * share:.1f}%."
        recs.append({"rank": 0, "retrofit_id": rid, "name": cat["name"], "suitability": suit,
                     "reason": reason, "order_rationale": ORDER_RATIONALE.get(rid, ""),
                     "individual_saving": ind, "indicative_cost_gbp": cat.get("indicative_cost_gbp"),
                     "cost_source": cat.get("cost_source"), "model_probability": f.get("model_probability"),
                     "impact_source": cat["impact_source"], "method_status": cat["status"]})
    for i, r in enumerate(recs, 1):
        r["rank"] = i

    # 3b. budget-aware multi-objective package ranking (not for what-ifs: the customer chose the package there)
    packages, basis = None, "all feasible upgrades" if scenario is None else "your what-if scenario"
    sap0, sap_src = current_sap(prop)
    if scenario is None and state0 and optimise_packages:
        saved_budget = prop["constraints"].get("budget_gbp")
        budget = budget_gbp if budget_gbp is not None else saved_budget
        bsrc = "request" if budget_gbp is not None else ("your saved budget" if saved_budget is not None else None)

        def intensity_after(st: Dict) -> Optional[float]:
            if not area or intensity is None:
                return None
            return round((st["elec"] + st["gas"] + pv_self + st["pv_self"]) / area, 1)

        def score_of(p_after: Dict, ia: Optional[float]):
            s = compute_score(p_after, ia, _score_estimates(p_after))
            return s["score"], s["classification"]

        packages = optimise(prop, state0, recs, sc["score"], sap0, score_of, intensity_after, budget, bsrc,
                            include_grants, min_suitability)
        if budget is not None:
            rec_id = packages["picks"].get("recommended")
            package_ids = next((x["retrofits"] for x in packages["packages"] if x["id"] == rec_id), [])
            basis = (f"best balanced package within your £{budget:,.0f} budget" if package_ids
                     else f"no package fits your £{budget:,.0f} budget")

    # 4. package savings with interactions ---------------------------------------------------
    if state0:
        after = simulate(state0, package_ids)
        sv = saving(state0, after)
        sum_ind = round(sum(r["individual_saving"]["total_kwh"] for r in recs if r["retrofit_id"] in package_ids), 1)
        package = {"retrofits": package_ids,
                   "after_energy": {"electricity_kwh": round(after["elec"], 1), "gas_kwh": round(after["gas"], 1),
                                    "total_kwh": round(after["elec"] + after["gas"], 1)},
                   "savings": sv, "sum_of_individual_kwh": sum_ind,
                   "interaction_adjustment_kwh": round(sv["total_kwh"] - sum_ind, 1),
                   "steps": after["steps"], "basis": basis,
                   "label": "Estimate, not a guarantee" + (" (baseline is modelled, not metered)" if be["source"] == "modelled" else "")}
        if purchased and purchased > 0:
            ip = {"available": True, "pct": round(100 * (purchased - package["after_energy"]["total_kwh"]) / purchased, 1),
                  "reason": None if be["source"] == "metered" else "Baseline energy is modelled (no full year of meter data)."}
        else:
            ip = {"available": False, "pct": None, "reason": "Baseline purchased energy is zero, so a percentage cannot be computed."}
    else:
        sv, after = None, None
        package = {"retrofits": package_ids, "after_energy": {"electricity_kwh": None, "gas_kwh": None, "total_kwh": None},
                   "savings": {"electricity_kwh": None, "gas_kwh": None, "total_kwh": None},
                   "sum_of_individual_kwh": None, "interaction_adjustment_kwh": None, "steps": [], "basis": basis,
                   "label": "Unavailable: not enough energy data"}
        ip = {"available": False, "pct": None, "reason": "Baseline energy unavailable (too little meter data and too few home details)."}

    # 5. carbon, rating/score after, value ------------------------------------------------------
    carbon = carbon_reduction(sv)
    p_after = apply_all(prop, package_ids)
    s_after = sap_after(prop, package_ids)
    if s_after is not None:
        p_after["energy_rating"] = {"sap_score": int(round(s_after)), "band": sap_to_band(s_after)}
    int_after = None
    if after is not None and area and intensity is not None:
        int_after = round((package["after_energy"]["total_kwh"] + pv_self + after["pv_self"]) / area, 1)
    sc_after = compute_score(p_after, int_after, _score_estimates(p_after))
    value = value_impact(prop, package_ids)

    report = {
        "meta": {"report_id": str(uuid.uuid4()), "property_id": prop["property_id"],
                 "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                 "data_as_of": ann["data_as_of"], "data_label": prop.get("data_label"),
                 "methods": METHODS, "disclaimer": DISCLAIMER},
        "property_summary": {"property_type": prop.get("property_type"),
                             "year_built": str(prop.get("year_built")) if prop.get("year_built") else None,
                             "floor_area_m2": str(area) if area else None, "region": prop.get("region"),
                             "postcode_district": prop.get("postcode_district"),
                             "epc_band": prop["energy_rating"].get("band") or (sap_to_band(sap0) if sap0 else None),
                             "epc_band_source": "recorded" if prop["energy_rating"].get("band") or prop["energy_rating"].get("sap_score") else sap_src,
                             "heating": (prop.get("heating") or {}).get("system")},
        "data_quality": {"months_available": ann["months_available"], "months_missing": ann["months_missing"],
                         "annualisation": ann["annualisation"], "imputed_fields": imputed_fields, "warnings": ann["warnings"],
                         "scenario_notes": notes},
        "baseline_energy": {"electricity_kwh_yr": e, "gas_kwh_yr": g, "purchased_kwh_yr": purchased,
                            "demand_kwh_yr": demand, "intensity_kwh_m2": round(demand / area, 1) if demand is not None and area else None,
                            "source": be["source"], "modelled_range_10_90": be["range"],
                            "space_heating_kwh_yr": be["space_heating_kwh_yr"],
                            "gas_space_heating_kwh_yr": be["space_heating_kwh_yr"] if (prop.get("heating") or {}).get("fuel") == "gas" else None,
                            "gas_space_heating_method": be["space_heating_method"]},
        "green_home_score": sc,
        "poor_performance": {"is_poor": is_poor, "key_issues": issues},
        "improvement_potential": ip,
        "recommendations": recs,
        "excluded_retrofits": excluded,
        "package": package,
        "packages": packages,
        "carbon": carbon,
        "score_after": {"score": sc_after["score"] if package_ids else sc["score"],
                        "classification": sc_after["classification"] if package_ids else sc["classification"],
                        "sap_after": round(s_after, 1) if s_after is not None else None,
                        "method_status": "implemented",
                        # per-component breakdown after the package (internal: the assistant explains "score now"
                        # from it; the public API model leaves it out)
                        "components": (sc_after if package_ids else sc)["components"]},
        "property_value": value,
        "customer_memory": {"customer_id": prop.get("customer_id"),
                            "rejected_retrofits": memory.get("rejected_retrofits", []),
                            "notes": memory.get("notes", []),
                            "effect": [x["name"] + " left out because you said no to it before." for x in excluded
                                       if x["retrofit_id"] in memory.get("rejected_retrofits", [])]
                                      + [f"{c.get('retrofit')} marked as already done" for c in memory.get("completed_retrofits", [])],
                            "events": memory.get("events", [])},
    }
    report["explanation"] = explain(report, question, use_llm=use_llm)
    return report


_PORTFOLIO: Dict[str, List[Dict]] = {}
_PORTFOLIO_LOCK = threading.Lock()


def clear_portfolio_cache(customer_id: Optional[str] = None) -> None:
    """Drop the cached portfolio (rebuilding it scores every sample home, ~30 s). With a customer_id, only when
    that customer's memory can change it: i.e. they own one of the sample homes (the demo customers). A
    signed-in customer's own home is never in the portfolio, so their preferences leave the cache alone."""
    if customer_id is not None and not any(p.get("customer_id") == customer_id for p in load_samples()):
        return
    _PORTFOLIO.clear()


def _portfolio_rows() -> List[Dict]:
    rows = []
    for p in load_samples():
        r = assess(p, use_llm=False, optimise_packages=False)
        gs = r["green_home_score"]
        rows.append({"property_id": p["property_id"], "property_type": p.get("property_type"), "region": p.get("region"),
                     "score": gs["score"], "classification": gs["classification"],
                     "improvement_potential_pct": r["improvement_potential"]["pct"],
                     "baseline_source": r["baseline_energy"]["source"],
                     "is_poor": r["poor_performance"]["is_poor"],
                     "key_issues": [i["code"] for i in r["poor_performance"]["key_issues"]],
                     "top_retrofits": [x["name"] for x in r["recommendations"][:3]],
                     "label": p.get("display_name") or p["property_id"],
                     "source": "epc" if p["property_id"].startswith("EPC-") else "demo",
                     "epc_band": r["property_summary"].get("epc_band"),
                     "score_after": r["score_after"]["score"],
                     "carbon_t_co2e_yr": r["carbon"]["total_t_co2e_yr"],
                     "net_kwh_saving": r["package"]["savings"]["total_kwh"],
                     "value_uplift_pct": r["property_value"].get("uplift_pct")})
    rows.sort(key=lambda x: -(x["improvement_potential_pct"] if x["improvement_potential_pct"] is not None else -1))
    return rows


def portfolio(only_poor: bool = False, limit: Optional[int] = None) -> List[Dict]:
    """Homes ranked by improvement potential. Computed once and cached (cleared when customer memory changes)."""
    with _PORTFOLIO_LOCK:
        if "all" not in _PORTFOLIO:
            _PORTFOLIO["all"] = _portfolio_rows()
        rows = _PORTFOLIO["all"]
    rows = [{k: v for k, v in r.items() if k != "is_poor"} for r in rows if r["is_poor"] or not only_poor]
    return rows[:limit] if limit else rows
