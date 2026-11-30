"""Live evaluation of the LLM layer against the brief's targets (PS2, section 11):
groundedness >= 90%, factual accuracy >= 90%, unsupported claims < 5%.

What it does
    Sends a fixed set of held-out scenarios to a RUNNING engine (local or hosted) with Gemini switched on,
    then scores every explanation automatically against the report the engines computed for it:
      * explain-demo   8 demo homes, "explain my score / what first / how much"
      * explain-epc    12 held-out EPC test homes (never used in training)
      * whatif-explicit 8 what-ifs with chosen upgrades (heat pump only, infeasible requests, interactions)
      * whatif-freetext 8 what-ifs in plain English (the LLM parser picks the upgrades, the engines re-run)
      * data-scenario  8 homes with missing, sparse, zero or CONFLICTING inputs (the brief's scenario tests)

How it scores (no human in the loop, so it is reproducible)
    Groundedness      every number in the reply must match a number of the computed report (after rounding;
                      sign-free, so "rises by 4,850.7" matches -4850.7). Reported per number and per reply.
    Factual accuracy  each checkable statement counts as one claim; a claim is wrong when the report says
                      otherwise. Checks: score and classification named, EPC band named, "goes up by -X"
                      sign errors, "gas falls to zero" for a home that uses no gas, "the biggest saving is X"
                      when X is not the biggest, a pound value called an "uplift". Numbers count as claims too.
    Unsupported       numbers with no match in the report, as a share of all claims.
    Also reported     what-if parsing accuracy (did the engines run the scenario the question asked for?),
                      completeness (infeasible upgrades, data warnings and conflicts mentioned?), template
                      fallback rate, latency and retry count.
    The checks catch the error types we have seen; they cannot judge every free-text sentence, so a sample of
    replies should still be read by a person (the JSON output keeps every reply for that).

Usage
    python training/llm_eval.py --base https://<your-app>.vercel.app      (hosted; Gemini key set there)
    python training/llm_eval.py --base http://localhost:8000              (local; GEMINI_API_KEY in backend/.env)
    python training/llm_eval.py --score reports/llm_eval/raw_<tag>.json    (re-score saved replies offline)
Output: reports/llm_eval/raw_<tag>.json (every reply + the report facts used) and summary_<tag>.json.
"""
from __future__ import annotations

import argparse
import json
import re
import time
from pathlib import Path
from typing import Dict, List, Optional

REPORTS = Path(__file__).resolve().parents[1] / "reports" / "llm_eval"
CLASSES = ["Highly efficient", "Good", "Moderate", "Poor", "Very poor"]
BANDS = [(92, "A"), (81, "B"), (69, "C"), (55, "D"), (39, "E"), (21, "F"), (1, "G")]
TARGETS = {"groundedness_pct": 90.0, "factual_accuracy_pct": 90.0, "unsupported_claims_pct": 5.0}


def band_of(sap: Optional[float]) -> Optional[str]:
    if sap is None:
        return None
    return next((b for f, b in BANDS if sap >= f), "G")


# ------------------------------------------------------------------------------------------------
# Scenario set (held out: none of these questions or homes were used to write the prompts)
# ------------------------------------------------------------------------------------------------
def _months(n: int, e: float, g: float) -> List[Dict]:
    return [{"month": f"2025-{i + 1:02d}", "electricity_kwh": e, "gas_kwh": g} for i in range(n)]


BASE_HOME = {"property_type": "semi_detached", "year_built": 1965, "floor_area_m2": 90, "region": "North West",
             "postcode_district": "M20", "heating": {"system": "condensing_gas_boiler", "fuel": "gas"},
             "insulation": {"roof_type": "pitched", "loft_mm": 100, "wall_type": "cavity_unfilled"},
             "glazing": {"type": "double"}, "renewables": {"solar_pv_kwp": 0}, "smart_controls": "programmer_roomstat",
             "current_value": {"estimate_gbp": 300000}, "energy_rating": {"band": "D", "sap_score": 60},
             "energy_usage": _months(12, 280, 1000), "constraints": {"outdoor_space_for_heat_pump": True}}


def cases() -> List[Dict]:
    q_demo = "Explain my score and tell me what I should improve first, and how much I could save."
    q_epc = "How green is my home today, and which upgrade would save the most energy?"
    out = [{"id": f"A-{p}", "cat": "explain-demo", "q": q_demo, "method": "GET", "path": f"/api/properties/{p}/report",
            "params": {"question": q_demo}} for p in [f"P1000{i}" for i in range(1, 9)]]
    out += [{"id": f"B-EPC-T{7 + 12 * k:05d}", "cat": "explain-epc", "q": q_epc, "method": "GET",
             "path": f"/api/properties/EPC-T{7 + 12 * k:05d}/report", "params": {"question": q_epc}} for k in range(12)]

    def w(i, pid, ids, q, expect=None):
        return {"id": i, "cat": "whatif-explicit", "q": q, "method": "POST", "path": "/api/whatif",
                "body": {"property_id": pid, "retrofits": ids, "question": q}, "expect_scenario": expect or ids}
    out += [w("C1", "P10001", ["heat_pump"], "What happens to my bills and carbon if I only install a heat pump?"),
            w("C2", "P10001", ["loft_insulation", "heat_pump"], "What if I insulate the loft and then add a heat pump?"),
            w("C3", "P10001", ["cavity_wall_insulation"], "What if I get cavity wall insulation?"),
            w("C4", "P10002", ["solar_pv"], "What if I put solar panels on my flat?"),
            w("C5", "P10005", ["solid_wall_insulation", "heat_pump"], "Can I add solid wall insulation and a heat pump to my listed cottage?"),
            w("C6", "P10008", ["heat_pump"], "What if I replace my storage heaters with a heat pump?"),
            w("C7", "P10003", ["solar_pv", "smart_thermostat"], "What if I add solar panels and a smart thermostat?"),
            w("C8", "P10006", ["heat_pump"], "What if I install another heat pump?")]

    def f(i, pid, q, expect):  # expect: the upgrade ids the question asks about (None = "the whole plan")
        return {"id": i, "cat": "whatif-freetext", "q": q, "method": "POST", "path": "/api/whatif",
                "body": {"property_id": pid, "question": q}, "expect_scenario": expect}
    out += [f("D1", "P10001", "What if I only install a heat pump?", ["heat_pump"]),
            f("D2", "P10001", "Should I insulate the loft before getting a heat pump? What changes if I do both?", ["loft_insulation", "heat_pump"]),
            f("D3", "P10004", "What if I add solar panels and double glazing?", ["solar_pv", "double_glazing"]),
            f("D4", "P10003", "What if I fit triple glazing and a wind turbine?", ["double_glazing"]),
            f("D5", "P10007", "What if I install a heat pump in my empty flat?", ["heat_pump"]),
            f("D6", "P10008", "What if I do everything you recommend?", None),
            f("D7", "P10005", "What if I insulate the walls of my cottage?", ["cavity_wall_insulation", "solid_wall_insulation"]),
            f("D8", "P10002", "Can I get a heat pump for my flat?", ["heat_pump"])]

    def a(i, prop):
        return {"id": i, "cat": "data-scenario", "q": None, "method": "POST", "path": "/api/assess", "body": prop}
    listed = {**BASE_HOME, "property_id": "EVAL-LISTED", "insulation": {"roof_type": "pitched", "loft_mm": 100, "wall_type": "solid_uninsulated"},
              "constraints": {"listed_building": True, "conservation_area": True, "outdoor_space_for_heat_pump": True}}
    out += [a("E1", {"property_id": "EVAL-EMPTY"}),
            a("E2", {**BASE_HOME, "property_id": "EVAL-CONFLICT-BAND", "energy_rating": {"band": "A", "sap_score": 25}}),
            a("E3", {**BASE_HOME, "property_id": "EVAL-CONFLICT-HP-GAS", "heating": {"system": "heat_pump", "fuel": "gas"}}),
            a("E4", {**BASE_HOME, "property_id": "EVAL-ZERO-GAS", "energy_usage": _months(12, 280, 0)}),
            a("E5", {**BASE_HOME, "property_id": "EVAL-4-MONTHS", "energy_usage": _months(4, 280, 1000)}),
            a("E6", {**BASE_HOME, "property_id": "EVAL-LARGE-EFF", "property_type": "detached", "floor_area_m2": 320,
                     "energy_rating": {"band": "B", "sap_score": 84}, "smart_controls": "smart_thermostat",
                     "insulation": {"roof_type": "pitched", "loft_mm": 300, "wall_type": "cavity_filled"},
                     "energy_usage": _months(12, 450, 1300)}),
            {"id": "E7", "cat": "data-scenario", "q": "What if I add solid wall insulation and a heat pump?", "method": "POST",
             "path": "/api/whatif", "body": {"property": listed, "question": "What if I add solid wall insulation and a heat pump?"},
             "expect_scenario": ["solid_wall_insulation", "heat_pump"]},
            {"id": "E8", "cat": "data-scenario", "q": "What if I add a heat pump?", "method": "POST", "path": "/api/whatif",
             "body": {"property": {"property_id": "EVAL-SPARSE", "property_type": "flat"}, "question": "What if I add a heat pump?"},
             "expect_scenario": ["heat_pump"]}]
    for c in out:
        if c["id"] in ("E2", "E3", "E4"):
            c["expect_conflict_warning"] = True
    return out


# ------------------------------------------------------------------------------------------------
# Compact record of what a reply is checked against (also what the browser runner returns)
# ------------------------------------------------------------------------------------------------
NUM = re.compile(r"-?\d[\d,]*\.?\d*")


def report_numbers(obj, out=None) -> List[float]:
    out = [] if out is None else out
    if isinstance(obj, bool) or obj is None:
        return out
    if isinstance(obj, (int, float)):
        out.append(float(obj))
    elif isinstance(obj, str):
        for t in NUM.findall(obj):
            try:
                out.append(float(t.replace(",", "").rstrip(".")))
            except ValueError:
                pass
    elif isinstance(obj, dict):
        for k, v in obj.items():
            if k != "explanation":
                report_numbers(v, out)
    elif isinstance(obj, list):
        for v in obj:
            report_numbers(v, out)
    return out


def compact(case: Dict, status: int, r: Dict, ms: float) -> Dict:
    if status != 200:
        return {"id": case["id"], "cat": case["cat"], "q": case["q"], "status": status, "ms": ms,
                "detail": json.dumps(r)[:400], "expect_scenario": case.get("expect_scenario", "__none__")}
    ex = r.get("explanation") or {}
    recs = r.get("recommendations") or []
    best = max(((x["name"], (x.get("individual_saving") or {}).get("total_kwh")) for x in recs
                if (x.get("individual_saving") or {}).get("total_kwh") is not None), key=lambda t: t[1], default=None)
    sc, sa, pv = r.get("green_home_score") or {}, r.get("score_after") or {}, r.get("property_value") or {}
    return {"id": case["id"], "cat": case["cat"], "q": case["q"], "status": status, "ms": ms,
            "text": ex.get("text"), "generator": ex.get("generator"), "model": ex.get("model"),
            "llm_latency_ms": ex.get("latency_ms"), "attempts": len(ex.get("attempts") or []),
            "engine_grounding": ex.get("grounding"),
            "numbers": sorted(set(round(abs(x), 4) for x in report_numbers(r))),
            "score": sc.get("score"), "classification": sc.get("classification"),
            "score_after": sa.get("score"), "classification_after": sa.get("classification"),
            "band": (r.get("property_summary") or {}).get("epc_band"), "sap_after": sa.get("sap_after"),
            "sap_before": ((r.get("property_value") or {}).get("sap_before")),
            "baseline_gas": (r.get("baseline_energy") or {}).get("gas_kwh_yr"),
            "largest_saving": best[0] if best and best[1] > 0 else None,
            "recommendation_names": [x["name"] for x in recs],
            "scenario_ids": (r.get("scenario") or {}).get("scenario"),
            "plan": (r.get("package") or {}).get("retrofits"),
            "feasible_ids": [x["retrofit_id"] for x in recs],
            "scenario_notes": (r.get("data_quality") or {}).get("scenario_notes") or [],
            "warnings": (r.get("data_quality") or {}).get("warnings") or [],
            "expect_scenario": case.get("expect_scenario", "__none__"),
            "expect_conflict_warning": case.get("expect_conflict_warning", False)}


# ------------------------------------------------------------------------------------------------
# Scoring
# ------------------------------------------------------------------------------------------------
def _matches(v: float, nums: List[float]) -> bool:
    if v == 100:  # "out of 100"
        return True
    tol = max(0.51, abs(v) * 0.01)
    return any(abs(n - v) <= tol or abs(n * 100 - v) <= tol or abs(n / 1000 - v) <= tol for n in nums)


def score_reply(c: Dict) -> Dict:
    t = c.get("text") or ""
    claims, wrong = [], []

    def claim(ok: bool, what: str):
        claims.append(what)
        if not ok:
            wrong.append(what)

    # numbers (groundedness): CO2 / CO₂ subscripts and "m²" are not figures
    nums, unver = 0, []
    for m in NUM.finditer(t):
        if re.search(r"CO₂?$|CO$", t[max(0, m.start() - 3):m.start()]):
            continue
        tok = m.group(0).rstrip(".").rstrip(",")
        try:
            v = abs(float(tok.replace(",", "")))
        except ValueError:
            continue
        nums += 1
        if not _matches(v, c.get("numbers", [])):
            unver.append(tok)
    # score and classification named in the text
    for m in re.finditer(r"\bscores?(?: is| of)?\s+(\d+)", t, re.I):
        claim(int(m.group(1)) in (c.get("score"), c.get("score_after")), f"score {m.group(1)}")
    for m in re.finditer(r"(?:classif\w* (?:as|of)|classed as|rated as|considered|in the|puts it in the|category of)\s+"
                         r"(highly efficient|very poor|good|moderate|poor)\b", t, re.I):
        cls = next(k for k in CLASSES if k.lower() == m.group(1).lower())
        claim(cls in (c.get("classification"), c.get("classification_after")), f"classification {cls}")
    for m in re.finditer(r"\b[Bb]and (?:of )?([A-G])\b", t):
        claim(m.group(1) in (c.get("band"), band_of(c.get("sap_before")), band_of(c.get("sap_after"))), f"band {m.group(1)}")
    # sign wording: "goes up by -4850.7"
    for m in re.finditer(r"\b(goes up|go up|rises?|rising|increases?|up)\b[^.]{0,25}?\bby\s+-\d", t, re.I):
        claim(False, f"sign wording '{m.group(0)}'")
    # "gas use falls to zero" for a home that uses no gas
    if re.search(r"gas (use )?(falls|drops|goes) to zero", t, re.I):
        claim(bool(c.get("baseline_gas")), "gas falls to zero")
    # "the upgrade that saves the most is X"
    for sent in re.split(r"(?<=[.!?])\s+", t):  # judged sentence by sentence
        if c.get("largest_saving") and re.search(r"\b(most|biggest|largest)\b", sent, re.I) \
                and re.search(r"\bsav(e|es|ing|ings)\b", sent, re.I):
            low = sent.lower()
            named = [n for n in c.get("recommendation_names", []) if n.lower().split(" (")[0] in low]
            if len(named) == 1:
                claim(c["largest_saving"] in named, f"largest saving named {named[0]}")
    # a pound value called an "uplift"
    if re.search(r"uplift[^.]{0,40}\d{3},?\d{3}", t, re.I):
        claim(False, "value range called an uplift")
    n_claims = len(claims) + nums
    out = {"numbers": nums, "unverified_numbers": unver, "claims": n_claims,
           "wrong_claims": wrong, "n_wrong": len(wrong) + len(unver)}
    # completeness (reported separately; not part of the three targets)
    comp = {}
    if c.get("scenario_notes"):
        comp["mentions_scenario_note"] = bool(re.search(r"cannot|can't|not (be )?(added|suitable|possible|modelled|calculated|in our)|isn't|already", t, re.I))
    if c.get("expect_conflict_warning"):
        comp["conflict_warned_by_engine"] = any(w.startswith(("Conflicting", "No gas use", "Gas use is recorded")) for w in c.get("warnings", []))
        comp["conflict_mentioned"] = bool(re.search(r"conflict|check (the|your)|disagree|does not match|doesn't match|although", t, re.I))
    out["completeness"] = comp
    return out


def scenario_ok(c: Dict) -> Optional[bool]:
    exp = c.get("expect_scenario", "__none__")
    if exp == "__none__":
        return None
    if c.get("status") != 200:
        return False
    got = c.get("scenario_ids") or []
    if exp is None:  # "everything": the whole feasible plan
        return set(got) == set(c.get("feasible_ids") or got)
    feasible = set(c.get("feasible_ids") or [])
    feasible_expected = [i for i in exp if i in feasible] or exp
    if set(got) in (set(exp), set(feasible_expected)):
        return True
    # "add X" where X is not in the plan: the plan plus X is also a faithful reading
    return not set(exp) <= feasible and set(got) == feasible | set(exp)


def summarise(rows: List[Dict], tag: str, manual: Optional[Dict] = None) -> Dict:
    """manual: {case id: [{"quote": ..., "issue": ...}]} - wrong statements a reviewer found that the automatic
    checks cannot see (each adds one checked claim and one wrong claim)."""
    replies = [r for r in rows if r.get("status") == 200 and r.get("text")]
    llm = [r for r in replies if r.get("generator") == "llm"]
    scored = {r["id"]: score_reply(r) for r in replies}
    for cid, items in (manual or {}).items():
        if cid in scored:
            scored[cid]["claims"] += len(items)
            scored[cid]["n_wrong"] += len(items)
            scored[cid]["wrong_claims"] += [f"[reviewer] {x['issue']}: \"{x['quote']}\"" for x in items]
    nums = sum(s["numbers"] for s in scored.values())
    unver = sum(len(s["unverified_numbers"]) for s in scored.values())
    claims = sum(s["claims"] for s in scored.values())
    wrong = sum(s["n_wrong"] for s in scored.values())
    resp_ok = sum(1 for s in scored.values() if s["n_wrong"] == 0)
    sc = [scenario_ok(r) for r in rows]
    sc = [x for x in sc if x is not None]
    comp = [v for s in scored.values() for v in s["completeness"].values()]
    lat = sorted(r["ms"] for r in replies)
    res = {"tag": tag, "n_cases": len(rows), "n_replies": len(replies), "n_llm_replies": len(llm),
           "template_fallback_pct": round(100 * (1 - len(llm) / len(replies)), 1) if replies else None,
           "refused_or_error": [{"id": r["id"], "status": r.get("status"), "detail": r.get("detail")} for r in rows if r.get("status") != 200],
           "groundedness_pct": round(100 * (nums - unver) / nums, 1) if nums else 100.0,
           "replies_fully_grounded_pct": round(100 * sum(1 for s in scored.values() if not s["unverified_numbers"]) / len(scored), 1),
           "factual_accuracy_pct": round(100 * (claims - wrong) / claims, 1) if claims else 100.0,
           "replies_without_error_pct": round(100 * resp_ok / len(scored), 1),
           "unsupported_claims_pct": round(100 * unver / claims, 2) if claims else 0.0,
           "whatif_scenario_correct_pct": round(100 * sum(sc) / len(sc), 1) if sc else None,
           "completeness_pct": round(100 * sum(comp) / len(comp), 1) if comp else None,
           "latency_ms_p50": lat[len(lat) // 2] if lat else None, "latency_ms_p95": lat[int(0.95 * (len(lat) - 1))] if lat else None,
           "retries": sum(1 for r in replies if (r.get("attempts") or 0) > 1),
           "claims_checked": claims, "numbers_checked": nums, "targets": TARGETS,
           "per_case": {k: {**v, "scenario_ok": scenario_ok(next(r for r in rows if r["id"] == k))} for k, v in scored.items()}}
    res["meets_targets"] = (res["groundedness_pct"] >= TARGETS["groundedness_pct"] and
                            res["factual_accuracy_pct"] >= TARGETS["factual_accuracy_pct"] and
                            res["unsupported_claims_pct"] < TARGETS["unsupported_claims_pct"])
    return res


def run_live(base: str) -> List[Dict]:
    import httpx
    rows = []
    with httpx.Client(base_url=base.rstrip("/"), timeout=60) as cl:
        for c in cases():
            t0 = time.perf_counter()
            resp = cl.get(c["path"], params=c.get("params")) if c["method"] == "GET" else cl.post(c["path"], json=c["body"])
            rows.append(compact(c, resp.status_code, resp.json(), round(1000 * (time.perf_counter() - t0))))
            print(c["id"], resp.status_code, rows[-1].get("generator"))
    return rows


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", help="engine base URL, e.g. http://localhost:8000")
    ap.add_argument("--score", help="re-score a saved raw_<tag>.json")
    ap.add_argument("--tag", default=time.strftime("%Y%m%d-%H%M"))
    a = ap.parse_args()
    REPORTS.mkdir(parents=True, exist_ok=True)
    if a.score:
        rows = json.loads(Path(a.score).read_text(encoding="utf-8"))
        tag = Path(a.score).stem.replace("raw_", "")
    else:
        rows, tag = run_live(a.base), a.tag
        (REPORTS / f"raw_{tag}.json").write_text(json.dumps(rows, indent=1, ensure_ascii=False), encoding="utf-8")
    lab = REPORTS / f"manual_labels_{tag}.json"
    s = summarise(rows, tag, json.loads(lab.read_text(encoding="utf-8")) if lab.exists() else None)
    s["manual_labels_file"] = lab.name if lab.exists() else None
    (REPORTS / f"summary_{tag}.json").write_text(json.dumps(s, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps({k: v for k, v in s.items() if k != "per_case"}, indent=1))


if __name__ == "__main__":
    main()
