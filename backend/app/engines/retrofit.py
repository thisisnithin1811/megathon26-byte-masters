"""Retrofit feasibility and suitability.

Two layers:
1. HARD RULES decide feasibility (physically possible, not already done, not rejected by the customer,
   not blocked by a known constraint). Infeasible retrofits are listed as excluded, with the reason.
2. A TRAINED MODEL sets suitability for feasible fabric, controls and PV measures: the probability that an
   EPC assessment of a similar home recommends the measure (classifiers trained on 1.2M EPC homes and
   their recommendations; test AUC 0.95-0.99, see reports/epc_metrics.json).
       p >= 0.50 -> High,   0.20 <= p < 0.50 -> Medium,   p < 0.20 -> Low
   Heritage constraints cap suitability at Low. Heat pumps have no EPC recommendation label in the data,
   so their suitability is rule-based.
3. BENEFIT CHECK (in pipeline.py, after savings are computed): the EPC software only recommends some
   measures below fixed thresholds (e.g. loft top-ups at <= ~75-100 mm), so a feasible upgrade that saves
   >= 5% of this home's purchased energy is never shown below Medium, and one saving < 1% is never High.
"""
from __future__ import annotations

from typing import Dict, List, Tuple

from .. import ml
from .savings import CATALOGUE

ORDER_RATIONALE = {
    "loft_insulation": "Insulate first: it lowers the heat the home needs, so later upgrades can be smaller.",
    "cavity_wall_insulation": "Fabric upgrade: do this before changing the heating system.",
    "solid_wall_insulation": "Fabric upgrade: do this before changing the heating system.",
    "double_glazing": "Fabric upgrade: reduces heat loss before the heating system is sized.",
    "smart_thermostat": "Low-cost control upgrade: works with the current or a new heating system.",
    "heat_pump": "Fit after insulation, so the heat pump can be smaller and runs more efficiently.",
    "solar_pv": "Add last: it then offsets the electricity that a heat pump adds.",
}

GAS_OR_HP = {"condensing_gas_boiler", "non_condensing_gas_boiler", "heat_pump", "oil_boiler", "lpg_boiler"}
HIGH, MEDIUM = 0.50, 0.20


def _suit_from_p(p, default: str) -> str:
    if p is None:
        return default
    return "High" if p >= HIGH else ("Medium" if p >= MEDIUM else "Low")


def _p_text(p) -> str:
    return "" if p is None else f" EPC assessors recommended this for {100 * p:.0f}% of similar homes."


def assess_feasibility(prop: Dict, memory: Dict | None = None) -> Tuple[List[Dict], List[Dict]]:
    ins, gl, ren = prop.get("insulation") or {}, prop.get("glazing") or {}, prop.get("renewables") or {}
    heat, con = prop.get("heating") or {}, prop.get("constraints") or {}
    ptype = prop.get("property_type")
    heritage = con.get("listed_building") or con.get("conservation_area")
    done = {c["retrofit"] for c in prop.get("completed_retrofits", [])}
    rejected = set((memory or {}).get("rejected_retrofits", []))
    feasible, excluded = [], []

    def add(rid, suit, reason, p=None):
        capped = bool(heritage and rid in ("double_glazing", "solid_wall_insulation", "solar_pv", "heat_pump"))
        if capped and suit != "Low":
            suit, reason = "Low", reason + " Listed or conservation status may need consent."
        feasible.append({"retrofit_id": rid, "suitability": suit, "reason": reason, "model_probability": p,
                         "heritage_capped": capped})

    def skip(rid, reason):
        excluded.append({"retrofit_id": rid, "name": CATALOGUE[rid]["name"], "reason": reason})

    for rid in CATALOGUE:
        if rid in done:
            skip(rid, "Already installed (completed retrofit on record).")
            continue
        if rid in rejected:
            skip(rid, "You told us you do not want this, so we left it out.")
            continue
        p = ml.recommendation_probability(prop, rid) if ml.available() else None

        if rid == "loft_insulation":
            rt, mm = ins.get("roof_type"), ins.get("loft_mm")
            if rt == "dwelling_above":
                skip(rid, "There is another home above, so there is no loft to insulate.")
            elif rt == "flat":
                skip(rid, "Flat roof: needs specialist flat-roof insulation, which is not in our catalogue.")
            elif rt == "pitched" and mm is not None and mm >= 200:
                skip(rid, f"Loft already has {mm} mm of insulation.")
            elif rt == "pitched" and mm is not None:
                add(rid, _suit_from_p(p, "High" if mm < 100 else "Medium"),
                    f"Loft has only {mm} mm of insulation; 270 mm is the target." + _p_text(p), p)
            else:
                add(rid, "Low", "Loft insulation depth is unknown; a survey should confirm it first.", None)

        elif rid == "cavity_wall_insulation":
            if ins.get("wall_type") == "cavity_unfilled":
                add(rid, _suit_from_p(p, "High"), "The cavity walls are not insulated." + _p_text(p), p)
            elif ins.get("wall_type") in (None, "unknown"):
                skip(rid, "Wall type unknown; we need it before recommending wall insulation.")
            else:
                skip(rid, "Walls are not unfilled cavity walls.")

        elif rid == "solid_wall_insulation":
            if ins.get("wall_type") == "solid_uninsulated":
                add(rid, _suit_from_p(p, "Medium"), "Solid walls without insulation lose a lot of heat; "
                    "internal or external insulation is disruptive and costly." + _p_text(p), p)
            elif ins.get("wall_type") in (None, "unknown"):
                skip(rid, "Wall type unknown; we need it before recommending wall insulation.")
            else:
                skip(rid, "Walls are not uninsulated solid walls.")

        elif rid == "double_glazing":
            t = gl.get("type")
            if t in ("double", "triple") and (gl.get("glazed_proportion_pct") or 100) >= 100:
                skip(rid, "Already fully double or triple glazed.")
            elif t in ("single", "secondary", "partial_double", "double"):
                reason = {"single": "Single glazing loses the most heat through windows.",
                          "secondary": "Secondary glazing helps, but double glazing seals better.",
                          }.get(t, "Some windows are still single glazed.")
                add(rid, _suit_from_p(p, "High" if t == "single" else "Medium"), reason + _p_text(p), p)
            else:
                skip(rid, "Glazing type unknown; we need it before recommending new windows.")

        elif rid == "smart_thermostat":
            ctrl, system = prop.get("smart_controls"), heat.get("system")
            if ctrl in ("smart_thermostat", "smart_zoned", "programmer_roomstat_trvs"):
                skip(rid, "Full heating controls (room thermostat and TRVs, or smart controls) are already fitted; our data "
                          "cannot measure extra savings from smart features.")
            elif system not in GAS_OR_HP:
                skip(rid, "Works with boilers and heat pumps; storage or direct electric heaters need different controls.")
            elif ctrl in (None, "unknown"):
                add(rid, "Low", "Current heating controls are unknown; check what is fitted first.", p)
            else:
                add(rid, _suit_from_p(p, "Medium"), "Basic controls waste heat; a smart thermostat with a room thermostat and "
                    "TRVs heats rooms only when needed." + _p_text(p), p)

        elif rid == "heat_pump":
            system, outdoor = heat.get("system"), con.get("outdoor_space_for_heat_pump")
            if system == "heat_pump":
                skip(rid, "A heat pump is already installed.")
            elif outdoor is False:
                skip(rid, "No outdoor space recorded for the heat pump unit.")
            elif not heat.get("fuel"):
                skip(rid, "Heating fuel unknown; we need it before recommending a heat pump.")
            elif heat.get("fuel") not in ("gas", "electricity"):
                skip(rid, "Current heating fuel is outside our energy model (only grid electricity and gas are metered).")
            else:
                weak_fabric = (ins.get("roof_type") == "pitched" and (ins.get("loft_mm") or 0) < 200) or \
                              ins.get("wall_type") in ("cavity_unfilled", "solid_uninsulated")
                if ptype == "flat":
                    suit, why = "Low", "Flats often have no space for the outdoor unit."
                elif outdoor is None:
                    suit, why = "Medium", "Check there is outdoor space for the unit."
                else:
                    suit, why = "High", "There is space for the unit, and it would replace a higher-carbon heating system."
                if weak_fabric:
                    why += " Best done after insulation."
                effect = ("Gas use falls to zero but electricity use rises. " if heat.get("fuel") == "gas" else
                          "It needs much less electricity than electric heaters for the same heat. ")
                add(rid, suit, "Replaces the current heating with a heat pump. " + effect + why, None)

        elif rid == "solar_pv":
            orient = con.get("roof_orientation", "unknown")
            if (ren.get("solar_pv_kwp") or 0) > 0:
                skip(rid, "Solar panels are already installed.")
            elif ptype == "flat":
                skip(rid, "Flats usually have no roof of their own for panels.")
            elif orient == "north":
                skip(rid, "The roof faces north, so the panels would produce too little.")
            else:
                reason = {"south": "South-facing roof.", "east_west": "East or west facing roof: works, with lower output."}.get(
                    orient, "Roof orientation unknown; confirm it with a survey.")
                suit = _suit_from_p(p, "Medium")
                if orient == "east_west" and suit == "High":
                    suit = "Medium"
                if orient == "unknown" and suit == "High":
                    suit = "Medium"
                add(rid, suit, reason + _p_text(p), p)
    return feasible, excluded
