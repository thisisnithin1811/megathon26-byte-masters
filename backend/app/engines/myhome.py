"""My home: retrofit tracker, 3D state, gamified score and neighbourhood leaderboards.

Everything numeric comes from the engines:
  - "baseline" = the home as the customer entered it (pipeline.assess, full feasible plan).
  - "now" = the engines re-run with ONLY the retrofits the customer has applied (assess(prop, scenario=applied)),
    so the score, per-fuel savings, carbon and value after those upgrades are model outputs, never estimates.
  - The 3D model's state = apply_all(prop, applied): the same feature changes the engines use.

Green points (documented, deterministic, computed from engine outputs only):
  points = 100 x retrofits applied
         + 10 x Green Home Score points gained (score now - baseline, never negative)
         + 1 x every 10 kg CO2e/yr cut (engine carbon result for the applied set)
Levels (small early gaps so the first upgrades move you up): Seedling 0, Sprout 100, Sapling 250, Oak 450,
Forest 700.

Neighbourhood = the home's postcode district; if fewer than MIN_NEIGHBOURS homes share it, the region.
Two boards: Green points (customers only; others shown under anonymous aliases) and Green Home Score
(customers' homes now + the real, anonymised held-out EPC sample homes, so the board is never empty).
"""
from __future__ import annotations

import hashlib
from datetime import date
from typing import Dict, List, Optional

from .. import db, pipeline
from .savings import CATALOGUE, apply_all

LEVELS = [(0, "Seedling"), (100, "Sprout"), (250, "Sapling"), (450, "Oak"), (700, "Forest")]
MIN_NEIGHBOURS = 5
POINTS_RULE = ("100 points per retrofit applied + 10 per Green Home Score point gained "
               "+ 1 per 10 kg CO2e a year cut (all from the engines)")
BADGES = {
    "first_step": ("First step", "Applied your first retrofit"),
    "insulator": ("Insulator", "Insulated the loft or the walls"),
    "glazing_pro": ("Draught buster", "Upgraded to double glazing"),
    "smart_home": ("Smart home", "Fitted smart heating controls"),
    "electrified": ("Electrified", "Swapped fossil heating for a heat pump"),
    "solar_powered": ("Solar powered", "Generating your own electricity"),
    "class_up": ("Moving up", "Your Green Home classification improved"),
    "full_house": ("Full house", "Applied every retrofit that suits your home"),
}


class NotYourHome(LookupError):
    pass


def alias(user_id: str) -> str:
    return "Neighbour " + hashlib.sha256(user_id.encode()).hexdigest()[:4].upper()


def features(p: Dict) -> Dict:
    """The facts the 3D model draws (same fields the engines use)."""
    ins, gl, ren, heat = p.get("insulation") or {}, p.get("glazing") or {}, p.get("renewables") or {}, p.get("heating") or {}
    return {"property_type": p.get("property_type"), "floor_area_m2": p.get("floor_area_m2"),
            "year_built": p.get("year_built"), "roof_type": ins.get("roof_type"), "loft_mm": ins.get("loft_mm"),
            "wall_type": ins.get("wall_type"), "glazing_type": gl.get("type"),
            "glazed_proportion_pct": gl.get("glazed_proportion_pct"), "solar_pv_kwp": ren.get("solar_pv_kwp") or 0,
            "heating_system": heat.get("system"), "smart_controls": p.get("smart_controls"),
            "roof_orientation": (p.get("constraints") or {}).get("roof_orientation")}


def level_of(points: int) -> Dict:
    current = [lv for lv in LEVELS if points >= lv[0]][-1]
    nxt = next((lv for lv in LEVELS if lv[0] > points), None)
    return {"name": current[1], "floor": current[0], "next_name": nxt[1] if nxt else None,
            "next_at": nxt[0] if nxt else None,
            "progress_pct": 100.0 if not nxt else round(100 * (points - current[0]) / (nxt[0] - current[0]), 1),
            "levels": [{"name": n, "at": a} for a, n in LEVELS]}


def game_score(applied_ids: List[str], feasible_ids: List[str], base: Dict, now: Optional[Dict]) -> Dict:
    s0 = base["green_home_score"]["score"]
    s1 = now["score_after"]["score"] if now else s0
    carbon_kg = (now["carbon"]["total_kg_co2e_yr"] if now and now["carbon"]["available"] else 0.0) or 0.0
    kwh = (now["package"]["savings"]["total_kwh"] if now else 0.0) or 0.0
    gained = max(0, (s1 or s0) - s0)
    parts = {"retrofits": 100 * len(applied_ids), "score_gain": 10 * gained, "carbon": int(max(0.0, carbon_kg) // 10)}
    points = sum(parts.values())
    badges = []
    if applied_ids:
        badges.append("first_step")
    if {"loft_insulation", "cavity_wall_insulation", "solid_wall_insulation"} & set(applied_ids):
        badges.append("insulator")
    for rid, badge in (("double_glazing", "glazing_pro"), ("smart_thermostat", "smart_home"),
                       ("heat_pump", "electrified"), ("solar_pv", "solar_powered")):
        if rid in applied_ids:
            badges.append(badge)
    if now and now["score_after"]["classification"] != base["green_home_score"]["classification"] and gained > 0:
        badges.append("class_up")
    if feasible_ids and set(feasible_ids) <= set(applied_ids):
        badges.append("full_house")
    return {"points": points, "breakdown": parts, "rule": POINTS_RULE, "level": level_of(points),
            "badges": [{"id": b, "name": BADGES[b][0], "description": BADGES[b][1]} for b in badges],
            "badges_available": [{"id": k, "name": v[0], "description": v[1]} for k, v in BADGES.items()],
            "score_baseline": s0, "score_now": s1, "score_gain": gained,
            "carbon_saved_kg": round(carbon_kg, 1), "kwh_saved": round(kwh, 1)}


def _owned(user_id: str, property_id: str) -> Dict:
    home = db.my_home(user_id)
    for p in ([home] if home else []):
        if p["property_id"] == property_id:
            # the home exactly as entered: no customer-memory overrides, so baseline and scenario stay comparable
            # and applied retrofits are never treated as "already done" (which would remove them from the scenario)
            return {k: v for k, v in p.items() if k != "customer_id"}
    raise NotYourHome(f"Home {property_id} is not one of your saved homes")


def _neighbourhood(prop: Dict) -> Dict:
    district = (prop.get("postcode_district") or "").strip().upper() or None
    return {"district": district, "region": prop.get("region")}


def dashboard(user_id: str, property_id: str) -> Dict:
    prop = _owned(user_id, property_id)
    base = pipeline.assess(prop, use_llm=False)
    feasible = [r["retrofit_id"] for r in base["recommendations"]]
    applied_rows = [r for r in db.list_applied(user_id, property_id) if r["retrofit_id"] in CATALOGUE]
    applied_ids = [r["retrofit_id"] for r in applied_rows]
    now = pipeline.assess(prop, scenario=applied_ids, use_llm=False) if applied_ids else None
    game = game_score(applied_ids, feasible, base, now)
    hood = _neighbourhood(prop)
    db.upsert_game_score({"user_id": user_id, "property_id": property_id, **hood, "points": game["points"],
                          "property_type": prop.get("property_type"),
                          "level": game["level"]["name"], "retrofits_applied": len(applied_ids),
                          "score_baseline": game["score_baseline"], "score_now": game["score_now"],
                          "carbon_saved_kg": game["carbon_saved_kg"], "kwh_saved": game["kwh_saved"],
                          "badges": [b["id"] for b in game["badges"]]})
    applied_by_id = {r["retrofit_id"]: r for r in applied_rows}
    options = []
    for r in base["recommendations"]:
        options.append({"retrofit_id": r["retrofit_id"], "name": r["name"], "suitability": r["suitability"],
                        "reason": r["reason"], "individual_saving": r["individual_saving"],
                        "indicative_cost_gbp": r["indicative_cost_gbp"], "applied": r["retrofit_id"] in applied_by_id,
                        "applied_on": (applied_by_id.get(r["retrofit_id"]) or {}).get("applied_on"),
                        "cost_gbp": (applied_by_id.get(r["retrofit_id"]) or {}).get("cost_gbp")})
    board = leaderboard(user_id, property_id, prop=prop)
    return {"property_id": property_id, "label": prop.get("display_name") or property_id,
            "neighbourhood": hood, "baseline": base, "now": now, "applied": applied_rows, "options": options,
            "game": game, "rank": board["you"], "ranks": board["ranks"],
            "model": {"before": features(prop), "now": features(apply_all(prop, applied_ids)),
                      "applied": [{"retrofit_id": r["retrofit_id"], "name": CATALOGUE[r["retrofit_id"]]["name"],
                                   "applied_on": r.get("applied_on")} for r in applied_rows]}}


def apply(user_id: str, property_id: str, retrofit_id: str, applied_on: Optional[str] = None,
          cost_gbp: Optional[float] = None, notes: Optional[str] = None) -> Dict:
    prop = _owned(user_id, property_id)
    if retrofit_id not in CATALOGUE:
        raise ValueError(f"Unknown retrofit '{retrofit_id}'")
    base = pipeline.assess(prop, use_llm=False, optimise_packages=False)
    feasible = {r["retrofit_id"] for r in base["recommendations"]}
    if retrofit_id not in feasible:
        why = next((x["reason"] for x in base["excluded_retrofits"] if x["retrofit_id"] == retrofit_id), "not feasible")
        raise ValueError(f"{CATALOGUE[retrofit_id]['name']} does not suit this home: {why}")
    when = applied_on or date.today().isoformat()
    date.fromisoformat(when)  # validates YYYY-MM-DD
    if cost_gbp is not None and cost_gbp < 0:
        raise ValueError("Cost cannot be negative")
    db.add_applied(user_id, property_id, retrofit_id, when, cost_gbp, (notes or "")[:500] or None)
    return dashboard(user_id, property_id)


def undo(user_id: str, property_id: str, retrofit_id: str) -> Dict:
    _owned(user_id, property_id)
    db.remove_applied(user_id, property_id, retrofit_id)
    return dashboard(user_id, property_id)


SCOPES = ("district", "region", "all")
TOP_N = 10       # rows shown from the top of each board
AROUND_YOU = 2   # rows shown above and below you when you are outside the top N


def classification_of(score: Optional[int]) -> Optional[str]:
    from .score import CLASS_BANDS
    if score is None:
        return None
    return next(name for floor, name in CLASS_BANDS if score >= floor)


def _ranked(rows: List[Dict], key: str) -> List[Dict]:
    """Sort by `key` (descending) with standard competition ranking: ties share a rank (1, 1, 1, 4)."""
    rows = sorted(rows, key=lambda r: (-r[key], not r.get("you", False)))
    prev, rank = None, 0
    for i, r in enumerate(rows, 1):
        if r[key] != prev:
            rank, prev = i, r[key]
        r["rank"] = rank
    return rows


def _window(rows: List[Dict]) -> List[Dict]:
    """Top N, plus your row and its neighbours if you are further down (with a gap marker between)."""
    you = next((i for i, r in enumerate(rows) if r.get("you")), None)
    if you is None or you < TOP_N:
        return rows[:TOP_N]
    lo, hi = max(TOP_N, you - AROUND_YOU), min(len(rows), you + AROUND_YOU + 1)
    out = rows[:TOP_N]
    if lo > TOP_N:
        out.append({"gap": True})
    return out + rows[lo:hi]


def _you(rows: List[Dict], key: str) -> Optional[Dict]:
    r = next((r for r in rows if r.get("you")), None)
    if r is None:
        return None
    tied = sum(1 for x in rows if x[key] == r[key]) > 1
    return {"rank": r["rank"], "of": len(rows), key: r[key], "tied": tied}


def _plural(n: int, word: str) -> str:
    return f"{n} {word}" + ("" if n == 1 else "s")


def _one_per_customer(rows: List[Dict], user_id: str, property_id: Optional[str]) -> List[Dict]:
    """One score row per customer, so a customer with leftover copies of their home (saved before the one-home
    rule) is never ranked against themselves. You: the home being viewed. Others: the copy with the most
    progress (same rule as db.pick_home_to_keep)."""
    best: Dict[str, Dict] = {}
    for g in rows:
        u = g["user_id"]
        if u == user_id and property_id and g["property_id"] != property_id:
            continue
        cur = best.get(u)
        if cur is None or ((g.get("retrofits_applied") or 0), (g.get("points") or 0)) > \
                ((cur.get("retrofits_applied") or 0), (cur.get("points") or 0)):
            best[u] = g
    return list(best.values())


def leaderboard(user_id: str, property_id: Optional[str] = None, prop: Optional[Dict] = None,
                scope: Optional[str] = None) -> Dict:
    """Green points board (customers) and Green Home Score board (customers' homes + held-out EPC homes) for one
    of three scopes, plus your rank in every scope. scope=None picks the neighbourhood automatically: the
    postcode district if it has at least MIN_NEIGHBOURS homes, else the region, else all homes."""
    if prop is None and property_id:
        prop = _owned(user_id, property_id)
    hood = _neighbourhood(prop) if prop else {"district": None, "region": None}

    epc = {p["property_id"]: p for p in pipeline.load_samples() if p["property_id"].startswith("EPC-")}
    homes: List[Dict] = []
    for row in pipeline.portfolio():
        p = epc.get(row["property_id"])
        if p:
            homes.append({"who": f"EPC home {row['property_id'][-4:]}", "kind": "epc", "score": row["score"],
                          "classification": row["classification"], "property_type": row["property_type"],
                          "district": (p.get("postcode_district") or "").upper() or None, "region": row["region"],
                          "retrofits_applied": 0, "points": 0, "level": "EPC record", "you": False})
    users = _one_per_customer(db.list_game_scores(limit=10000), user_id, property_id)
    types: Dict[str, Dict[str, Optional[str]]] = {}

    def ptype(g: Dict) -> Optional[str]:
        """Property type for a customer's home (older score rows were stored before the column existed)."""
        if g.get("property_type"):
            return g["property_type"]
        if g["user_id"] == user_id and g["property_id"] == property_id and prop:
            return prop.get("property_type")
        if g["user_id"] not in types:
            types[g["user_id"]] = {h["property_id"]: h.get("property_type") for h in db.list_saved_properties(g["user_id"])}
        return types[g["user_id"]].get(g["property_id"])

    def who(g: Dict) -> str:
        if g["user_id"] == user_id:
            return "You" if g["property_id"] == property_id else "Your other home"
        return alias(g["user_id"])

    for g in users:
        if g.get("score_now") is None:
            continue
        homes.append({"who": who(g), "kind": "customer", "score": g["score_now"],
                      "classification": classification_of(g["score_now"]), "property_type": ptype(g),
                      "district": g.get("district"), "region": g.get("region"),
                      "retrofits_applied": g["retrofits_applied"], "points": g["points"], "level": g["level"],
                      "you": g["user_id"] == user_id and g["property_id"] == property_id})
    players = [{"who": who(g), "you": g["user_id"] == user_id and g["property_id"] == property_id,
                "points": g["points"], "level": g["level"], "retrofits_applied": g["retrofits_applied"],
                "score_now": g["score_now"], "badges": len(g.get("badges") or []),
                "district": g.get("district"), "region": g.get("region")} for g in users]

    def in_scope(r: Dict, sc: str) -> bool:
        if sc == "district":
            return bool(hood["district"]) and r.get("district") == hood["district"]
        if sc == "region":
            return bool(hood["region"]) and r.get("region") == hood["region"]
        return True

    def label(sc: str) -> str:
        return {"district": "postcode district " + (hood["district"] or "(unknown)"),
                "region": hood["region"] or "your region (unknown)", "all": "all homes"}[sc]

    boards = {}
    for sc in SCOPES:
        boards[sc] = {"points": _ranked([dict(r) for r in players if in_scope(r, sc)], "points"),
                      "score": _ranked([dict(h) for h in homes if in_scope(h, sc)], "score")}

    if len(boards["district"]["score"]) >= MIN_NEIGHBOURS:
        auto = "district"
    elif hood["region"] and len(boards["region"]["score"]) >= MIN_NEIGHBOURS:
        auto = "region"
    else:
        auto = "all"
    chosen = scope if scope in SCOPES else auto
    b = boards[chosen]
    ranks = {sc: {"label": label(sc), "homes": len(boards[sc]["score"]), "players": len(boards[sc]["points"]),
                  "points": _you(boards[sc]["points"], "points"), "score": _you(boards[sc]["score"], "score")}
             for sc in SCOPES}
    n = len(b["score"])
    sparse = n < MIN_NEIGHBOURS
    wider = next((sc for sc in SCOPES[SCOPES.index(chosen) + 1:] if len(boards[sc]["score"]) >= MIN_NEIGHBOURS), None)
    return {"scope": chosen, "auto_scope": auto, "label": label(chosen), "neighbourhood": hood,
            "points_board": _window(b["points"]), "score_board": _window(b["score"]),
            "you": {"scope": chosen, "label": label(chosen), "points": ranks[chosen]["points"],
                    "score": ranks[chosen]["score"]},
            "ranks": ranks,
            "sparse": {"is_sparse": sparse, "homes": n, "suggest": wider if sparse else None,
                       "message": (f"Only {_plural(n, 'home')} in {label(chosen)} so far." if sparse else None)},
            "rule": POINTS_RULE,
            "note": "Ties share a rank. Other customers are shown under anonymous aliases. EPC homes are real, "
                    "anonymised held-out certificates scored by the same engines (no retrofits tracked)."}


# ------------------------------------------------------------------------------------------------
# Digital twin: today (with the retrofits already applied) vs a proposed set of extra upgrades.
# Engines only (use_llm=False), so a toggle answers in well under a second.
# ------------------------------------------------------------------------------------------------
def _state(r: Dict, factors: Dict, upgraded: bool) -> Dict:
    """Absolute yearly figures for one engine run. upgraded=False reads the home as entered (the baseline
    report's own package is the full recommended plan, which must not count as 'today')."""
    pv, be = r["property_value"], r["baseline_energy"]
    if upgraded:
        after = r["package"]["after_energy"]
        elec, gas = after["electricity_kwh"], after["gas_kwh"]
        score, cls = r["score_after"]["score"], r["score_after"]["classification"]
        band, lo, hi, up = pv.get("rating_after"), (pv.get("value_range_gbp") or {}).get("low"),             (pv.get("value_range_gbp") or {}).get("high"), pv.get("uplift_pct")
    else:
        elec, gas = be["electricity_kwh_yr"], be["gas_kwh_yr"]
        score, cls = r["green_home_score"]["score"], r["green_home_score"]["classification"]
        band, lo, hi, up = pv.get("rating_before") or r["property_summary"].get("epc_band"), pv.get("baseline_gbp"),             pv.get("baseline_gbp"), None
    kg = round(elec * factors["electricity"] + gas * factors["gas"], 1) if elec is not None and gas is not None else None
    return {"retrofits": r["package"]["retrofits"] if upgraded else [], "score": score, "classification": cls,
            "epc_band": band, "electricity_kwh": elec, "gas_kwh": gas, "emissions_kg_yr": kg,
            "value_low": lo, "value_high": hi, "uplift_pct": up, "baseline_value": pv.get("baseline_gbp")}


def simulate(user_id: str, property_id: str, proposed: List[str]) -> Dict:
    import time as _time

    from .carbon import FACTORS

    t0 = _time.perf_counter()
    prop = _owned(user_id, property_id)
    factors = {f: v["kg_co2e_per_kwh"] for f, v in FACTORS.items()} if isinstance(FACTORS, dict) else \
        {f["fuel"]: f["kg_co2e_per_kwh"] for f in FACTORS}
    applied = [r["retrofit_id"] for r in db.list_applied(user_id, property_id) if r["retrofit_id"] in CATALOGUE]
    base = pipeline.assess(prop, use_llm=False, optimise_packages=False)
    feasible = [r["retrofit_id"] for r in base["recommendations"]]
    extra = [r for r in dict.fromkeys(proposed) if r in feasible and r not in applied]
    rejected = [r for r in proposed if r not in feasible and r not in applied]
    cur_r = pipeline.assess(prop, scenario=applied, use_llm=False) if applied else base
    plan = sorted(applied + extra, key=lambda r: CATALOGUE[r]["install_order"])
    pro_r = pipeline.assess(prop, scenario=plan, use_llm=False) if extra else cur_r
    cur = _state(cur_r, factors, upgraded=bool(applied))
    pro = _state(pro_r, factors, upgraded=bool(applied or extra))

    def diff(a, b):
        return None if a is None or b is None else round(a - b, 1)

    options = [{"retrofit_id": r["retrofit_id"], "name": r["name"], "suitability": r["suitability"],
                "install_order": CATALOGUE[r["retrofit_id"]]["install_order"],
                "group": CATALOGUE[r["retrofit_id"]].get("group") or _group(r["retrofit_id"]),
                "applied": r["retrofit_id"] in applied, "selected": r["retrofit_id"] in extra}
               for r in base["recommendations"]]
    options.sort(key=lambda o: o["install_order"])
    return {"property_id": property_id, "applied": applied, "proposed": extra, "plan_order": plan,
            "rejected": [{"retrofit_id": r, "reason": next((x["reason"] for x in base["excluded_retrofits"]
                                                             if x["retrofit_id"] == r), "not feasible")} for r in rejected],
            "options": options, "current": cur, "proposed_state": pro,
            "change": {"score": diff(pro["score"], cur["score"]),
                       "electricity_kwh": diff(cur["electricity_kwh"], pro["electricity_kwh"]),
                       "gas_kwh": diff(cur["gas_kwh"], pro["gas_kwh"]),
                       "emissions_kg_yr": diff(cur["emissions_kg_yr"], pro["emissions_kg_yr"])},
            "steps": pro_r["package"].get("steps", []) if extra else [],
            "interaction_adjustment_kwh": pro_r["package"].get("interaction_adjustment_kwh") if extra else None,
            "value_caveat": pro_r["property_value"]["caveat"],
            "engine": {"ms": int(1000 * (_time.perf_counter() - t0)), "llm_used": False,
                       "note": "Recalculated by the score, savings, carbon and value engines. No AI involved."},
            "model": {"now": features(apply_all(prop, applied)), "proposed": features(apply_all(prop, plan)),
                      "proposed_ids": extra, "applied_ids": applied}}


def _group(rid: str) -> str:
    return {"loft_insulation": "Insulation", "cavity_wall_insulation": "Insulation", "solid_wall_insulation": "Insulation",
            "double_glazing": "Insulation", "smart_thermostat": "Controls", "heat_pump": "Heating",
            "solar_pv": "Renewables"}.get(rid, "Other")
