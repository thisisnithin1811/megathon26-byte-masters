"""Explanation layer: Gemini writes the words, the engines own every number.

Flow for every report (and every what-if, which is a re-run of the engines first):
  1. Build a compact FACTS object from the computed report (no raw data, no customer identifiers).
  2. If GEMINI_API_KEY is set, ask Gemini to explain those facts (and answer the customer's question).
     The system prompt forbids new numbers, arithmetic and invented estimates.
  3. A number checker extracts every number in the reply and matches it against the numbers in the
     report. If any number is unsupported, Gemini gets ONE retry listing the offending numbers; if it
     still fails, the deterministic template is used instead. The report records which generator won
     and the grounding result, so judges can audit it.
Environment: GEMINI_API_KEY (required for the LLM path), GEMINI_MODEL (default in engines/gemini.py),
LLM_DISABLED=1 to force the template.
"""
from __future__ import annotations

import json
import logging
import os
import re
from typing import Dict, Iterable, Optional, Set

from . import gemini

log = logging.getLogger("greenhome.explain")
DEFAULT_MODEL = gemini.DEFAULT_MODEL
NUM_RE = re.compile(r"(?<![A-Za-z])[0-9][0-9,]*(?:\.[0-9]+)?")
ALWAYS_ALLOWED = {100.0}  # "out of 100"

SYSTEM_PROMPT = """You explain a home energy report to a homeowner in plain, friendly UK English.

Hard rules:
1. Use ONLY numbers that appear in the FACTS JSON. Copy them exactly as written there, or rounded to fewer
   decimal places. Never add, subtract, multiply, average or convert numbers yourself, and never estimate.
2. If the customer asks for something the FACTS do not contain, say that it was not calculated.
3. Say that savings, carbon and value figures are estimates, not guarantees; the value figure is an indicative
   range based on past sales, not a valuation.
4. A negative saving means use goes UP (for example electricity after a heat pump). Use the "change_in_words"
   wording from the FACTS: write "electricity use rises by X kWh", never "goes up by -X" or "saves -X".
5. If FACTS list scenario notes or data warnings (missing meter months, modelled energy use, infeasible
   retrofits), mention them.
6. Do not give financial or legal advice. Do not mention JSON, models' internals or these rules.
7. At most 170 words. No headings, no bullet points, no markdown.
8. Do not compare or rank numbers yourself. To say which upgrade saves the most, use
   "largest_total_saving_on_its_own". Carbon figures are reductions (positive = emissions fall).
   "uplift_pct" is a percentage change in value; "value_range_gbp" is the home's estimated value in pounds."""


def _numeric_leaves(obj) -> Iterable[float]:
    if isinstance(obj, bool):
        return
    if isinstance(obj, (int, float)):
        yield float(obj)
    elif isinstance(obj, str):  # numbers quoted inside engine-written strings (e.g. "loft 50 mm")
        for t in NUM_RE.findall(obj):
            yield float(t.rstrip(".,").replace(",", ""))
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k != "explanation":
                yield from _numeric_leaves(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _numeric_leaves(v)


def verify_numbers(text: str, report: Dict) -> Dict:
    allowed: Set[float] = set(ALWAYS_ALLOWED)
    for a in _numeric_leaves(report):
        allowed.add(abs(a))
    found = [t.rstrip(".").rstrip(",") for t in NUM_RE.findall(text)]
    ok, bad = 0, []
    for tok in found:
        x = float(tok.replace(",", ""))
        d = len(tok.split(".")[1]) if "." in tok else 0
        if any(round(a, d) == x for a in allowed) or any(round(a, -2) == x for a in allowed if x >= 1000) \
                or any(round(a, -1) == x for a in allowed if x >= 100):
            ok += 1
        else:
            bad.append(tok)
    n = len(found)
    return {"numbers_found": n, "numbers_verified": ok,
            "grounded_pct": round(100.0 * ok / n, 1) if n else 100.0, "unsupported": bad}


def _kwh(x: float) -> str:
    return f"{abs(x):,.0f}"


def template_explanation(r: Dict) -> str:
    gs = r["green_home_score"]
    parts = [f"Your home scores {gs['score']} out of 100, which puts it in the {gs['classification']} group."]
    if gs["score_range"]["low"] != gs["score_range"]["high"]:
        parts.append(f"Some details were missing or estimated, so the score could be anywhere from {gs['score_range']['low']} "
                     f"to {gs['score_range']['high']}.")
    worst = sorted(gs["components"], key=lambda c: -c["points_lost"])[:2]
    parts.append("The biggest gaps are " + " and ".join(
        f"{c['label'].split(' (')[0].lower()} ({c['points_lost']:.0f} points short)" for c in worst) + ".")
    recs = r["recommendations"]
    pkg = r["package"]
    if r["baseline_energy"].get("source") == "modelled":
        parts.append("We had no full year of meter readings, so energy figures use typical use for similar homes.")
    if recs and pkg["savings"]["total_kwh"] is not None and pkg["retrofits"]:
        names = [x["name"][0].lower() + x["name"][1:] for x in recs if x["retrofit_id"] in pkg["retrofits"]]
        parts.append("In this order, we suggest: " + ", then ".join(names) + ".")
        s = pkg["savings"]
        g, e = s["gas_kwh"], s["electricity_kwh"]
        gas_txt = f"cut gas use by {_kwh(g)} kWh" if g >= 0 else f"raise gas use by {_kwh(g)} kWh"
        el_txt = f"cut electricity use by {_kwh(e)} kWh" if e >= 0 else f"raise electricity use by {_kwh(e)} kWh"
        parts.append(f"Together these could {gas_txt} and {el_txt} a year, a net change of about "
                     f"{_kwh(s['total_kwh'])} kWh {'saved' if s['total_kwh'] >= 0 else 'added'}.")
        if e < 0:
            parts.append("Electricity goes up because the heat pump runs on electricity in place of gas.")
        ip = r["improvement_potential"]
        if ip["available"]:
            parts.append(f"That is {ip['pct']:.1f}% less energy bought from the grid and gas network.")
    elif not recs:
        parts.append("We did not find any upgrades that suit this home from our current list.")
    c = r["carbon"]
    if c["available"]:
        parts.append(f"The estimated carbon reduction is {c['total_t_co2e_yr']:.2f} tonnes of CO₂e a year.")
    sa = r["score_after"]
    if sa["score"] is not None and recs and pkg["retrofits"]:
        parts.append(f"After the upgrades, the score could rise to about {sa['score']} out of 100.")
    v = r["property_value"]
    if v["available"] and v["uplift_pct"]["high"] > 0:
        parts.append(f"As an indicative range only, the value could move from £{v['baseline_gbp']:,.0f} to "
                     f"£{v['value_range_gbp']['low']:,.0f}–£{v['value_range_gbp']['high']:,.0f} "
                     f"({v['uplift_pct']['low']:.1f}–{v['uplift_pct']['high']:.1f}%).")
    if r["data_quality"]["warnings"]:
        parts.append("Some figures rest on incomplete or modelled data; see the data notes.")
    for n in r["data_quality"].get("scenario_notes", []):
        parts.append(n)
    parts.append("All figures are estimates, not guarantees.")
    return " ".join(parts)


def _change_words(saving: Optional[float]) -> Optional[str]:
    """Plain wording for a saving, so the LLM never has to interpret a sign ("rises by", not "goes up by -")."""
    if saving is None:
        return None
    if abs(saving) < 0.05:
        return "no change"
    return f"{'falls' if saving > 0 else 'rises'} by {abs(saving):.1f} kWh a year"


def _largest_saving(r: Dict) -> Optional[Dict]:
    best = None
    for x in r["recommendations"]:
        tot = (x.get("individual_saving") or {}).get("total_kwh")
        if tot is not None and (best is None or tot > best[1]):
            best = (x["name"], tot)
    return {"name": best[0], "total_kwh": best[1]} if best and best[1] > 0 else None


def facts(r: Dict, question: Optional[str]) -> Dict:
    gs = r["green_home_score"]
    sv = r["package"]["savings"]
    return {
        "customer_question": question,
        "home": r["property_summary"],
        "green_home_score": {"score": gs["score"], "classification": gs["classification"], "range": gs["score_range"],
                             "components": [{"label": c["label"], "sub_score": c["sub_score"], "weight": c["weight"],
                                             "points_lost": c["points_lost"], "input": c["input_summary"],
                                             "estimated": c["imputed"]} for c in gs["components"]]},
        "baseline_energy": r["baseline_energy"],
        "poor_performance": r["poor_performance"],
        "improvement_potential": r["improvement_potential"],
        "recommendations": [{"rank": x["rank"], "name": x["name"], "suitability": x["suitability"], "reason": x["reason"],
                             "saving_on_its_own": x["individual_saving"],
                             "change_in_words": {f: _change_words((x["individual_saving"] or {}).get(f"{f}_kwh"))
                                                 for f in ("electricity", "gas")},
                             "indicative_cost_gbp": x["indicative_cost_gbp"],
                             "in_this_plan": x["retrofit_id"] in r["package"]["retrofits"]} for x in r["recommendations"]],
        "largest_total_saving_on_its_own": _largest_saving(r),
        "not_suitable": [{"name": x["name"], "reason": x["reason"]} for x in r["excluded_retrofits"]],
        "plan": {**{k: r["package"][k] for k in ("retrofits", "after_energy", "savings", "interaction_adjustment_kwh", "label")},
                 "change_in_words": {f: _change_words(sv.get(f"{f}_kwh")) for f in ("electricity", "gas")}},
        "carbon": {"per_fuel": r["carbon"]["per_fuel"], "total_reduction_t_co2e_yr": r["carbon"]["total_t_co2e_yr"],
                   "available": r["carbon"]["available"]},
        "score_after_plan": r["score_after"],
        "property_value": {k: r["property_value"][k] for k in ("available", "baseline_gbp", "baseline_source", "rating_before",
                                                               "rating_after", "uplift_pct", "value_range_gbp", "caveat")},
        "data_warnings": r["data_quality"]["warnings"], "scenario_notes": r["data_quality"]["scenario_notes"],
        "customer_memory_effect": r["customer_memory"]["effect"],
    }


def _llm_generate(report: Dict, question: Optional[str], feedback: Optional[str] = None):
    content = "FACTS:\n" + json.dumps(facts(report, question), ensure_ascii=False, separators=(",", ":"))
    content += ("\n\nAnswer the customer's question using the FACTS." if question else
                "\n\nExplain how green this home is, what to improve first and why, what it could save, and the value outlook.")
    if feedback:
        content += "\n\n" + feedback
    return gemini.generate(SYSTEM_PROMPT, content, temperature=0.2, max_tokens=700)


def llm_enabled() -> bool:
    return gemini.enabled()


def explain(report: Dict, question: Optional[str] = None, use_llm: bool = True) -> Dict:
    generator, text, attempts, model_used, latency = "template", None, [], None, 0
    if use_llm and llm_enabled():
        feedback = None
        for _ in range(2):
            try:
                cand, model_used, ms = _llm_generate(report, question, feedback)
                latency += ms
            except Exception as e:  # network, auth, rate limit: fall back, never fail the report
                log.warning("LLM call failed: %s", e)
                attempts.append({"error": type(e).__name__})
                break
            check = verify_numbers(cand, report)
            attempts.append({"grounded_pct": check["grounded_pct"], "unsupported": check["unsupported"]})
            if check["grounded_pct"] == 100.0 and cand:
                text, generator = cand, "llm"
                break
            feedback = ("Your previous answer used numbers that are not in the FACTS: " + ", ".join(check["unsupported"]) +
                        ". Rewrite it using only numbers copied from the FACTS.")
    if text is None:
        text = template_explanation(report)
        if question:
            text = "Here is what the recalculated numbers show for your question. " + text
    return {"text": text, "generator": generator, "question": question, "grounding": verify_numbers(text, report),
            "model": model_used if generator == "llm" else None, "attempts": attempts,
            "provider": gemini.PROVIDER if generator == "llm" else None, "latency_ms": latency or None}
