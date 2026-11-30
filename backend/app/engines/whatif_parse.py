"""Turn a free-text what-if question into a retrofit scenario (a list of catalogue ids).

The LLM's only job here is *selection*: it picks ids from a fixed enum (constrained JSON output) and
never sees or produces a number. The pipeline then re-runs every engine for that scenario, and only
then is the LLM asked to explain the recomputed results. A deterministic keyword parser is the
fallback and is also used to sanity-check the LLM's choice.
"""
from __future__ import annotations

import json
import re
from typing import Dict, List, Optional

from . import gemini
from .savings import CATALOGUE

KEYWORDS = {
    "loft_insulation": [r"\bloft", r"\broof insulation", r"\battic"],
    "cavity_wall_insulation": [r"\bcavity"],
    "solid_wall_insulation": [r"\bsolid wall", r"\bexternal wall", r"\binternal wall", r"\bewi\b", r"\biwi\b"],
    "double_glazing": [r"\bglazing", r"\bwindows?\b", r"\bdouble[- ]glaz"],
    "smart_thermostat": [r"\bthermostat", r"\bsmart control", r"\bheating control", r"\btrvs?\b", r"\bcontrols\b"],
    "heat_pump": [r"\bheat[- ]?pump", r"\bashp\b", r"\bair source"],
    "solar_pv": [r"\bsolar", r"\bpv\b", r"\bpanels?\b", r"\bphotovoltaic"],
}
GENERIC_INSULATION = ["loft_insulation", "cavity_wall_insulation", "solid_wall_insulation"]

# Upgrades people ask about that the catalogue does not model. Each maps to (phrase, nearest catalogue id or None).
# A what-if never invents an effect for these: the scenario note says what was (or was not) modelled instead.
UNSUPPORTED = [
    (r"\bwind\b|\bturbine", "a wind turbine", None),
    (r"\bbatter(y|ies)\b", "a home battery", None),
    (r"\bev\b|electric (car|vehicle)|car charg", "an electric-vehicle charger", None),
    (r"\bfloor insulation|insulat\w* (the |my )?floor", "floor insulation", None),
    (r"\bdraught", "draught proofing", None),
    (r"\bled\b|light ?bulbs?|lighting", "LED lighting", None),
    (r"\bbiomass", "a biomass boiler", None),
    (r"\bhydrogen", "a hydrogen boiler", None),
    (r"\bnew (gas )?boiler|\bboiler (upgrade|replacement)|\breplac\w* (my |the )?boiler", "a new boiler", None),
    (r"ground[- ]source|\bgshp\b", "a ground source heat pump", "heat_pump"),
    (r"\btriple[- ]glaz", "triple glazing", "double_glazing"),
    (r"solar (thermal|water|hot water)", "solar water heating", "solar_pv"),
]
_ALL_CUE = re.compile(r"\b(everything|all of|all the|full plan|whole plan|all upgrades|all your|all you)\b", re.I)
_KEEP_PLAN_CUE = re.compile(r"\b(also|as well|on top|plus|too|in addition)\b", re.I)


def unsupported_mentions(question: str) -> List[tuple]:
    q = (question or "").lower()
    return [(phrase, nearest) for pat, phrase, nearest in UNSUPPORTED if re.search(pat, q)]

SYSTEM = """You map a homeowner's what-if question about home energy upgrades to a scenario.
Return JSON only. Choose retrofit ids ONLY from the allowed list. Never invent ids and never output numbers.
mode:
 - "only": the customer wants exactly these retrofits and nothing else ("what if I only add solar?")
 - "add": add these to the current plan ("what if I also get a heat pump?")
 - "remove": take these out of the current plan ("what if I skip the heat pump?")
 - "all": the full recommended plan
 - "none": the message is not a what-if about choosing upgrades. Use "none" for greetings, "ok", thanks,
   general questions ("how much does solar cost?", "why is my score low?") and anything else that does not
   ask to add, remove, keep only or do all upgrades.
Asking whether they can or should get an upgrade ("can I get a heat pump?") is "only" with that id.
"Add X and Y" where X and Y are already in the current plan means "only" X and Y.
"Insulation" with no detail means every insulation id in the allowed list."""

NOT_A_WHATIF = ("This box only answers what-if questions about upgrades. Ask about adding, skipping or only doing "
                "specific upgrades, for example “What if I only add solar panels?” or “What if I skip the heat pump?”.")

# A what-if asks to change the plan; naming an upgrade alone ("how much is solar?") is not enough.
_SCENARIO_CUE = re.compile(
    r"\b(what if|what about|how about|suppose|supposing|imagine|if i|if we|instead|only|just|nothing but|without|"
    r"skip|no|not|remove|drop|exclude|leave out|also|add|adding|plus|as well|on top|everything|all of|full plan|"
    r"whole plan|install|installed|get|got|fit|fitted|put in|do|did|had|have)\b", re.I)


def is_whatif_text(question: str) -> bool:
    """Cheap pre-check: names at least one upgrade (or the whole plan) and reads like a change to the plan."""
    q = question or ""
    names_upgrade = bool(_keyword_ids(q)) or bool(re.search(r"\b(everything|all of|full plan|whole plan|all upgrades)\b", q, re.I))
    return names_upgrade and bool(_SCENARIO_CUE.search(q))


def _keyword_ids(q: str) -> List[str]:
    q = q.lower()
    ids = [rid for rid, pats in KEYWORDS.items() if any(re.search(p, q) for p in pats)]
    if re.search(r"\binsulat", q) and not any(i in ids for i in GENERIC_INSULATION):
        ids += GENERIC_INSULATION
    return ids


def _keyword_mode(q: str) -> str:
    q = q.lower()
    if re.search(r"\b(only|just|nothing but)\b", q):
        return "only"
    if re.search(r"\b(without|skip|no|not|remove|drop|instead of|exclude)\b", q):
        return "remove"
    if re.search(r"\b(also|add|as well|plus|on top)\b", q):
        return "add"
    if re.search(r"\b(everything|all of|full plan|whole plan|all the)\b", q):
        return "all"
    return "only"


def _apply(mode: str, ids: List[str], current: List[str], feasible: List[str]) -> List[str]:
    if mode == "all":
        return list(feasible)
    if mode == "add":
        return list(dict.fromkeys(current + ids))
    if mode == "remove":
        return [r for r in current if r not in ids]
    if mode == "only":
        return list(dict.fromkeys(ids))
    return list(current)


def parse(question: str, current_plan: List[str], feasible: List[str]) -> Dict:
    allowed = list(CATALOGUE.keys())
    kw_ids, kw_mode = _keyword_ids(question), _keyword_mode(question)
    result = {"question": question, "parser": "keywords", "mode": kw_mode, "retrofit_ids": kw_ids,
              "model": None, "latency_ms": None, "error": None}
    if gemini.enabled():
        schema = {"type": "OBJECT",
                  "properties": {"mode": {"type": "STRING", "enum": ["only", "add", "remove", "all", "none"]},
                                 "retrofit_ids": {"type": "ARRAY", "items": {"type": "STRING", "enum": allowed}}},
                  "required": ["mode", "retrofit_ids"]}
        user = json.dumps({"question": question, "allowed_retrofits": {k: CATALOGUE[k]["name"] for k in allowed},
                           "current_plan": current_plan}, ensure_ascii=False)
        try:
            text, model, ms = gemini.generate(SYSTEM, user, temperature=0.0, max_tokens=200, json_schema=schema)
            out = json.loads(text)
            ids = [i for i in out.get("retrofit_ids", []) if i in allowed]
            result.update(parser="llm", mode=out.get("mode", "only"), retrofit_ids=ids, model=model, latency_ms=ms)
        except Exception as e:  # any failure -> keyword parser result stands
            result["error"] = type(e).__name__
    _guard(result, question, kw_ids, kw_mode, current_plan)
    # upgrades outside the catalogue: say so, and model the nearest catalogue measure only when one exists
    notes = []
    for phrase, nearest in unsupported_mentions(question):
        if nearest and nearest in result["retrofit_ids"]:
            notes.append(f"{phrase[0].upper() + phrase[1:]} is not in our catalogue, so {CATALOGUE[nearest]['name'].lower()} was modelled instead.")
        else:
            notes.append(f"{phrase[0].upper() + phrase[1:]} is not in our catalogue, so it was not modelled.")
    result["notes"] = notes
    mode = result["mode"]
    if mode == "none":
        result["scenario"] = list(current_plan)
    else:
        result["scenario"] = _apply(mode, result["retrofit_ids"], current_plan, feasible)
    result["understood"] = mode != "none" and (bool(result["retrofit_ids"]) or mode == "all")
    if result["parser"] == "keywords":  # no LLM judgement available: also require what-if phrasing
        result["understood"] = result["understood"] and is_whatif_text(question)
    if not result["understood"] and notes:  # only non-catalogue upgrades were named
        result["message"] = (" ".join(notes) + " We can model: " +
                             ", ".join(v["name"].lower() for v in CATALOGUE.values()) + ".")
    return result


def _guard(result: Dict, question: str, kw_ids: List[str], kw_mode: str, current_plan: List[str]) -> None:
    """Deterministic checks on the LLM's choice (it selects ids only; these rules fix known misreadings)."""
    mode, ids = result["mode"], result["retrofit_ids"]
    if mode == "none" and kw_ids and is_whatif_text(question):
        # a named upgrade + a change cue ("can I get a heat pump?") is a what-if even if the LLM said otherwise
        result.update(mode=kw_mode if kw_mode != "all" else "only", retrofit_ids=kw_ids, parser=result["parser"] + "+keywords")
        return
    if mode in ("only", "add", "remove") and not ids and kw_ids:
        result["retrofit_ids"] = ids = kw_ids
    if mode == "all" and ids and not _ALL_CUE.search(question or ""):
        result["mode"] = "only"  # "loft before a heat pump? what if I do both?" names two upgrades, not the plan
    elif mode == "add" and ids and all(i in current_plan for i in ids) and not _KEEP_PLAN_CUE.search(question or ""):
        result["mode"] = "only"  # "add X and Y" when the plan already has them: the customer means just X and Y


def describe(scenario: List[str]) -> str:
    return ", ".join(CATALOGUE[r]["name"] for r in scenario if r in CATALOGUE) or "no upgrades"


def suggest_questions(feasible: List[str]) -> List[str]:
    """Example questions built only from this home's feasible retrofits (no numbers)."""
    names = {"solar_pv": "solar panels", "heat_pump": "a heat pump", "loft_insulation": "loft insulation",
             "cavity_wall_insulation": "cavity wall insulation", "double_glazing": "double glazing",
             "smart_thermostat": "a smart thermostat", "solid_wall_insulation": "solid wall insulation"}
    out: List[str] = []
    if "solar_pv" in feasible:
        out.append("What if I only add solar panels?")
    if "heat_pump" in feasible:
        out.append("What if I skip the heat pump?")
    fabric = [r for r in feasible if r in GENERIC_INSULATION]
    if fabric:
        out.append(f"What if I just do {names[fabric[0]]}?")
    if "smart_thermostat" in feasible and "heat_pump" in feasible:
        out.append("What if I add a smart thermostat and a heat pump only?")
    return out[:4]


def resolve(question: Optional[str], retrofits: Optional[List[str]], current_plan: List[str], feasible: List[str]) -> Dict:
    if retrofits is not None:
        return {"parser": "explicit", "scenario": retrofits, "mode": "only", "retrofit_ids": retrofits, "understood": True}
    return parse(question or "", current_plan, feasible)
