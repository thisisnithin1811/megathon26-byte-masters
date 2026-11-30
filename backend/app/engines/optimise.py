"""Budget-aware, multi-objective retrofit PACKAGE optimiser.

Individual upgrades do not add up: insulation shrinks the heat a heat pump has to supply, a heat pump turns gas
savings into extra electricity, and solar offsets that electricity. So we rank whole PACKAGES, not upgrades.

1. Candidates. Every non-empty subset of the FEASIBLE upgrades (hard rules + customer memory, retrofit.py).
   The catalogue has 7 measures, so there are at most 2^7 - 1 = 127 packages, and searching all of them is
   exact. A mixed-integer programme would need the non-linear interactions linearised. Above
   EXHAUSTIVE_MAX feasible measures, the search keeps the best BEAM packages at each package size (beam search).
2. Evaluation. Each package is simulated by the SAME sequential savings engine as the main plan, in install
   order, each upgrade acting on the home left by the previous one (savings.py). Packages sharing a prefix
   share its simulation, and the model calls of one package size run as one batch. Per package we get:
     electricity and gas kWh saved, CO2e cut (DESNZ factors), bill saving (Ofgem cap unit rates),
     installation cost low / mid / high (EPC indicative costs, minus eligible grants), SAP and Green Home Score after,
     and suitability (the weakest measure in it).
3. Budget. A package is within budget when its mid net cost <= budget. The report also says whether it still fits
   at the HIGH cost estimate.
4. Ranking. Within budget:
     * Pareto front: packages no other package beats on all of (lower cost, more kWh saved, more CO2e cut,
       bigger bill saving, higher score after).
     * Named picks: best savings per pound (bill saving / net cost), biggest energy saving, biggest CO2e cut,
       highest score.
     * Recommended: the highest balanced score. Each objective is scaled to 0..1 against the best candidate:
       0.30 savings per pound + 0.25 energy saved + 0.25 carbon cut + 0.20 score gain. The total is then
       multiplied by the package's suitability factor (High 1.0, Medium 0.85, Low 0.6).
       Weights are in data/costs_and_prices.json.
   So a cheap package can outrank an expensive one when it saves more per pound.

Money figures are estimates. Prices and grants are documented assumptions, and every result states them.
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Callable, Dict, List, Optional, Tuple

from .. import ml
from .carbon import carbon_reduction
from .savings import CATALOGUE, _apply, apply_target, needs_ratio, saving

MONEY = json.loads((Path(__file__).resolve().parent.parent / "data" / "costs_and_prices.json").read_text(encoding="utf-8"))
RATES = MONEY["unit_rates_gbp_per_kwh"]
SUIT_FACTOR = MONEY["suitability_factor"]
WEIGHTS = MONEY["balanced_weights"]
SUIT_ORDER = {"Low": 0, "Medium": 1, "High": 2}
EXHAUSTIVE_MAX = 12  # 2^12 - 1 = 4,095 packages; above this, beam search
BEAM = 64
TOP_N = 12
_ORDER = {rid: i for i, rid in enumerate(CATALOGUE)}  # catalogue order = install order (ties kept stable)

PICKS = {
    "recommended": "Recommended balance",
    "best_value": "Best savings per £",
    "max_energy": "Biggest energy saving",
    "max_carbon": "Biggest CO₂e cut",
    "max_score": "Highest score",
}


def measure_cost(rid: str) -> Dict[str, float]:
    """Gross installation cost of one measure: low / mid / high (mid = median if given, else the midpoint)."""
    c = CATALOGUE[rid].get("indicative_cost_gbp") or {}
    if c.get("median") is not None and c.get("low") is None:
        m = float(c["median"])
        return {"low": m, "mid": m, "high": m}
    lo, hi = float(c.get("low") or 0), float(c.get("high") or c.get("low") or 0)
    mid = float(c["median"]) if c.get("median") is not None else (lo + hi) / 2
    return {"low": lo, "mid": mid, "high": hi}


def grants_for(rids: List[str], region: Optional[str], include: bool) -> List[Dict]:
    if not include:
        return []
    return [{"id": g["id"], "name": g["name"], "retrofit": g["retrofit"], "amount_gbp": g["amount_gbp"]}
            for g in MONEY["grants"]
            if g["retrofit"] in rids and region and region not in g.get("regions_excluded", [])]


def package_cost(rids: List[str], region: Optional[str], include_grants: bool) -> Dict:
    gross = {k: sum(measure_cost(r)[k] for r in rids) for k in ("low", "mid", "high")}
    grants = grants_for(rids, region, include_grants)
    g = float(sum(x["amount_gbp"] for x in grants))
    return {"low": round(max(0.0, gross["low"] - g)), "mid": round(max(0.0, gross["mid"] - g)),
            "high": round(max(0.0, gross["high"] - g)), "gross_mid": round(gross["mid"]),
            "grant_gbp": round(g), "grants": grants}


def _search(state0: Dict, ids: List[str]) -> Dict[Tuple[str, ...], Dict]:
    """Simulate every package (or the beam). Prefix-sharing: a package is its prefix plus one more measure."""
    ids = sorted(ids, key=lambda r: _ORDER[r])
    n = len(ids)
    out: Dict[Tuple[str, ...], Dict] = {}
    frontier: List[Tuple[Tuple[str, ...], Dict]] = [((), state0)]
    while frontier:
        cands = []
        for subset, st in frontier:
            start = ids.index(subset[-1]) + 1 if subset else 0
            for j in range(start, n):
                cands.append((subset + (ids[j],), st, ids[j]))
        if not cands:
            break
        # one batched model call for every fabric/controls step at this package size
        need = [i for i, (_, st, rid) in enumerate(cands) if needs_ratio(rid)]
        ratios: Dict[int, float] = {}
        if need and ml.available():
            vals = ml.heating_demand_ratios([(cands[i][1]["prop"], apply_target(cands[i][1]["prop"], cands[i][2])) for i in need])
            ratios = dict(zip(need, vals))
        level = []
        for i, (subset, st, rid) in enumerate(cands):
            s = copy.deepcopy(st)
            _apply(s, rid, ratios.get(i))
            out[subset] = s
            level.append((subset, s))
        if n > EXHAUSTIVE_MAX and len(level) > BEAM:  # beam: keep the packages saving the most energy so far
            level.sort(key=lambda x: (x[1]["elec"] + x[1]["gas"]))
            level = level[:BEAM]
        frontier = level
    return out


def _dominates(a: Dict, b: Dict) -> bool:
    ka = (-a["cost"]["mid"], a["savings"]["total_kwh"], a["co2e_t_yr"] or 0, a["bill_saving_gbp_yr"]["total"], a["score_after"])
    kb = (-b["cost"]["mid"], b["savings"]["total_kwh"], b["co2e_t_yr"] or 0, b["bill_saving_gbp_yr"]["total"], b["score_after"])
    return all(x >= y for x, y in zip(ka, kb)) and any(x > y for x, y in zip(ka, kb))


def optimise(prop: Dict, state0: Dict, recs: List[Dict], score0: int, sap0: Optional[float],
             score_fn: Callable[[Dict, Optional[float]], Tuple[int, str]],
             intensity_fn: Callable[[Dict], Optional[float]],
             budget: Optional[float] = None, budget_source: Optional[str] = None,
             include_grants: bool = True, min_suitability: str = "Low") -> Dict:
    """Rank packages of the feasible upgrades. `recs` are the report's recommendations (feasible, with the
    final suitability). score_fn(prop_after, intensity_after) -> (score, classification)."""
    from .score import sap_to_band  # noqa: PLC0415
    from .savings import apply_all  # noqa: PLC0415

    suit = {r["retrofit_id"]: r["suitability"] for r in recs}
    ids = [rid for rid in suit if SUIT_ORDER[suit[rid]] >= SUIT_ORDER.get(min_suitability, 0)]
    region = prop.get("region")
    base = {"method": "exhaustive" if len(ids) <= EXHAUSTIVE_MAX else f"beam search (width {BEAM})",
            "budget_gbp": budget, "budget_source": budget_source, "include_grants": include_grants,
            "min_suitability": min_suitability,
            "prices": {"electricity_gbp_per_kwh": RATES["electricity"], "gas_gbp_per_kwh": RATES["gas"],
                       "source": MONEY["unit_rates_source"]},
            "weights": WEIGHTS, "suitability_factor": SUIT_FACTOR,
            "pick_labels": PICKS, "evaluated": 0, "within_budget": 0, "pareto_count": 0,
            "picks": {}, "packages": [], "frontier": [], "note": None}
    if not ids:
        base["note"] = "No feasible upgrade to combine."
        return base

    states = _search(state0, ids)
    keys = list(states)
    afters = [apply_all(prop, list(k)) for k in keys]
    deltas = ml.sap_deltas(prop, afters) if sap0 is not None and ml.available() else [0.0] * len(keys)
    single = {r["retrofit_id"]: r["individual_saving"]["total_kwh"] or 0.0 for r in recs}

    rows = []
    for k, st, p_after, d in zip(keys, states.values(), afters, deltas):
        rids = list(k)
        sv = saving(state0, st)
        carbon = carbon_reduction(sv)
        bill_e, bill_g = sv["electricity_kwh"] * RATES["electricity"], sv["gas_kwh"] * RATES["gas"]
        bill = bill_e + bill_g
        cost = package_cost(rids, region, include_grants)
        s_after = None if sap0 is None else float(min(100.0, max(1.0, sap0 + max(0.0, d))))
        if s_after is not None:
            p_after = {**p_after, "energy_rating": {"sap_score": int(round(s_after)), "band": sap_to_band(s_after)}}
        score_after, cls_after = score_fn(p_after, intensity_fn(st))
        weakest = min((suit[r] for r in rids), key=lambda s: SUIT_ORDER[s])
        sfac = sum(SUIT_FACTOR[suit[r]] for r in rids) / len(rids)
        sum_ind = sum(single.get(r, 0.0) for r in rids)
        rows.append({
            "id": "+".join(rids), "retrofits": rids, "names": [CATALOGUE[r]["name"] for r in rids],
            "cost": cost,
            "savings": sv,
            "interaction_adjustment_kwh": round(sv["total_kwh"] - sum_ind, 1),
            "bill_saving_gbp_yr": {"electricity": round(bill_e), "gas": round(bill_g), "total": round(bill)},
            "payback_years": round(cost["mid"] / bill, 1) if bill > 0 and cost["mid"] > 0 else None,
            "savings_per_pound": round(bill / cost["mid"], 4) if cost["mid"] > 0 else None,
            "kwh_per_1000_gbp": round(1000 * sv["total_kwh"] / cost["mid"]) if cost["mid"] > 0 else None,
            "co2e_t_yr": carbon["total_t_co2e_yr"],
            "kg_co2e_per_1000_gbp": round(1000 * (carbon["total_kg_co2e_yr"] or 0) / cost["mid"]) if cost["mid"] > 0 else None,
            "sap_after": round(s_after, 1) if s_after is not None else None,
            "band_after": sap_to_band(s_after) if s_after is not None else None,
            "score_after": score_after, "classification_after": cls_after, "score_gain": score_after - score0,
            "suitability": {"weakest": weakest, "factor": round(sfac, 3)},
            "within_budget": budget is None or cost["mid"] <= budget,
            "fits_at_high_estimate": budget is None or cost["high"] <= budget,
        })
    base["evaluated"] = len(rows)
    cands = [r for r in rows if r["within_budget"]]
    base["within_budget"] = len(cands)
    if not cands:
        cheapest = min(rows, key=lambda r: r["cost"]["mid"])
        base["note"] = (f"No package fits a budget of £{budget:,.0f}. The cheapest feasible upgrade, "
                        f"{cheapest['names'][0]}, costs about £{cheapest['cost']['mid']:,.0f}.")
        base["frontier"] = [_point(r) for r in rows]
        return base

    for r in cands:
        r["pareto"] = not any(_dominates(o, r) for o in cands if o is not r)
    # balanced score: each objective scaled to 0..1 against the best candidate, times the suitability factor
    top = {"spp": max((r["savings_per_pound"] or 0) for r in cands), "kwh": max(r["savings"]["total_kwh"] for r in cands),
           "co2": max((r["co2e_t_yr"] or 0) for r in cands), "gain": max(r["score_gain"] for r in cands)}

    def scaled(v, m):
        return max(0.0, v) / m if m and m > 0 else 0.0
    for r in cands:
        raw = (WEIGHTS["savings_per_pound"] * scaled(r["savings_per_pound"] or 0, top["spp"])
               + WEIGHTS["energy_saved"] * scaled(r["savings"]["total_kwh"], top["kwh"])
               + WEIGHTS["carbon_cut"] * scaled(r["co2e_t_yr"] or 0, top["co2"])
               + WEIGHTS["score_gain"] * scaled(r["score_gain"], top["gain"]))
        r["balanced_score"] = round(100 * raw * r["suitability"]["factor"], 1)

    cheaper_first = lambda r: r["cost"]["mid"]  # noqa: E731  (tie-break: the cheaper package wins)
    picks = {
        "recommended": max(cands, key=lambda r: (r["balanced_score"], -cheaper_first(r))),
        "best_value": max(cands, key=lambda r: ((r["savings_per_pound"] or -1), -cheaper_first(r))),
        "max_energy": max(cands, key=lambda r: (r["savings"]["total_kwh"], -cheaper_first(r))),
        "max_carbon": max(cands, key=lambda r: ((r["co2e_t_yr"] or 0), -cheaper_first(r))),
        "max_score": max(cands, key=lambda r: (r["score_after"], -cheaper_first(r))),
    }
    base["picks"] = {k: v["id"] for k, v in picks.items()}
    ranked = sorted(cands, key=lambda r: (-r["balanced_score"], r["cost"]["mid"]))
    shown = {r["id"] for r in ranked[:TOP_N]} | set(base["picks"].values())
    base["packages"] = [dict(r, rank=i) for i, r in enumerate(ranked, 1) if r["id"] in shown]
    base["pareto_count"] = sum(r["pareto"] for r in cands)
    base["frontier"] = [_point(r) for r in rows]
    return base


def _point(r: Dict) -> Dict:
    """Compact point for the cost vs saving chart (every package evaluated)."""
    return {"id": r["id"], "cost": r["cost"]["mid"], "bill": r["bill_saving_gbp_yr"]["total"],
            "kwh": r["savings"]["total_kwh"], "co2e": r["co2e_t_yr"], "within_budget": r["within_budget"],
            "pareto": r.get("pareto", False)}
