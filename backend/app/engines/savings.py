"""Per-fuel savings engine with retrofit interactions.

Retrofits are applied ONE AFTER ANOTHER in install order (fabric -> controls -> heating -> solar),
each acting on the home LEFT BY THE PREVIOUS ONE. So a package saving is not the sum of the
individual savings; the difference is reported as the interaction adjustment.

How each retrofit changes energy (evidence in data/retrofit_catalogue.json):
* fabric and controls ("epc_counterfactual"): the EPC heating-demand model predicts space-heating
  demand for the home before and after changing ONLY the upgraded feature. The fractional drop is
  multiplied by the metered calibration factor k (NEED) and applied to this home's space-heating kWh.
* heat pump ("heating_fuel_switch"): per-fuel physics with cited efficiencies.
* solar PV ("grid_electricity_imports"): metered NEED effect on grid imports (not on demand).

Sign convention: saving = baseline - after. A negative saving means consumption went UP
(for example electricity after a heat pump replaces a gas boiler).
"""
from __future__ import annotations

import copy
import json
from pathlib import Path
from typing import Dict, List, Optional

from .. import ml

CATALOGUE = {r["id"]: r for r in json.loads(
    (Path(__file__).resolve().parent.parent / "data" / "retrofit_catalogue.json").read_text(encoding="utf-8"))["retrofits"]}


def apply_target(prop: Dict, rid: str) -> Dict:
    """The home's features after one retrofit (used for the score, the rating and the models)."""
    p = copy.deepcopy(prop)
    for k in ("insulation", "glazing", "renewables", "heating"):
        p[k] = dict(p.get(k) or {})
    t = CATALOGUE[rid].get("target_state") or {}
    if "loft_mm" in t:
        p["insulation"]["roof_type"] = p["insulation"].get("roof_type") if p["insulation"].get("roof_type") not in (None, "unknown") else "pitched"
        p["insulation"]["loft_mm"] = max(p["insulation"].get("loft_mm") or 0, t["loft_mm"])
    if "wall_type" in t:
        p["insulation"]["wall_type"] = t["wall_type"]
    if "glazing_type" in t:
        p["glazing"] = {"type": t["glazing_type"], "glazed_proportion_pct": t["glazed_proportion_pct"]}
    if "smart_controls" in t:
        p["smart_controls"] = t["smart_controls"]
    if "heating_system" in t:
        p["heating"] = {**p["heating"], "system": t["heating_system"], "fuel": t["heating_fuel"]}
    if "solar_pv_kwp" in t:
        p["renewables"]["solar_pv_kwp"] = max(p["renewables"].get("solar_pv_kwp") or 0, t["solar_pv_kwp"])
    return p


def apply_all(prop: Dict, retrofits: List[str]) -> Dict:
    for rid in sorted(retrofits, key=lambda x: CATALOGUE[x]["install_order"]):
        prop = apply_target(prop, rid)
    return prop


def initial_state(prop: Dict, baseline: Dict) -> Optional[Dict]:
    e, g = baseline.get("electricity_kwh_yr"), baseline.get("gas_kwh_yr")
    if e is None or g is None:
        return None
    fuel = (prop.get("heating") or {}).get("fuel")
    space = baseline.get("space_heating_kwh_yr") or 0.0
    return {"elec": e, "gas": g, "elec0": e, "space": space, "fuel": fuel, "pv_self": 0.0, "hp": False,
            "prop": copy.deepcopy(prop), "steps": []}


def needs_ratio(rid: str) -> bool:
    return (CATALOGUE[rid].get("impact") or {}).get("method") == "epc_counterfactual"


def _apply(state: Dict, rid: str, ratio: Optional[float] = None) -> None:
    r = CATALOGUE[rid]
    imp = r.get("impact")
    if not imp:
        return
    q = imp["quantity"]
    if imp.get("method") == "epc_counterfactual":
        before = state["prop"]
        after = apply_target(before, rid)
        if ratio is None:
            ratio = ml.heating_demand_ratio(before, after)
        frac = imp["calibration_k"] * max(0.0, 1.0 - ratio)
        cut = state["space"] * frac
        state["space"] -= cut
        if state["fuel"] == "gas":
            state["gas"] -= cut
        elif state["fuel"] == "electricity":
            state["elec"] -= cut
        state["prop"] = after
        state["steps"].append({"retrofit": rid, "space_heating_reduction_frac": round(frac, 4)})
    elif q == "heating_fuel_switch" and not state["hp"]:
        eta, scop = imp["boiler_efficiency"], imp["scop"]
        if state["fuel"] == "gas":
            # ASSUMPTION: all gas is space heating + hot water (gas cooking treated as negligible)
            delivered = state["gas"] * eta
            state["elec"] += delivered / scop
            state["gas"] = 0.0
            state["space"] = state["space"] * eta / scop
        elif state["fuel"] == "electricity":
            new_space = state["space"] / scop  # resistive electric heating: 1 kWh in = 1 kWh of heat
            state["elec"] -= state["space"] - new_space
            state["space"] = new_space
        state["fuel"], state["hp"] = "electricity", True
        state["prop"] = apply_target(state["prop"], rid)
        state["steps"].append({"retrofit": rid, "scop": scop, "boiler_efficiency": eta})
    elif q == "grid_electricity_imports":
        # metered NEED effect: share of BASELINE grid imports (capped at what is left)
        cut = min(state["elec"], state["elec0"] * imp["reduction_frac"])
        state["elec"] -= cut
        state["pv_self"] += cut
        state["prop"] = apply_target(state["prop"], rid)
        state["steps"].append({"retrofit": rid, "grid_import_reduction_frac": imp["reduction_frac"]})


def simulate(state0: Dict, retrofits: List[str]) -> Dict:
    state = copy.deepcopy(state0)
    for rid in sorted(retrofits, key=lambda x: CATALOGUE[x]["install_order"]):
        _apply(state, rid)
    return state


def saving(state0: Dict, after: Dict) -> Dict:
    de, dg = state0["elec"] - after["elec"], state0["gas"] - after["gas"]
    return {"electricity_kwh": round(de, 1), "gas_kwh": round(dg, 1), "total_kwh": round(de + dg, 1)}
