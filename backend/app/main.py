"""FastAPI app: the HTTP layer over the pipeline.

Run locally:   uvicorn app.main:app --reload --port 8000      (interactive docs at /docs)

Identity: the Next.js server authenticates the user with Clerk and forwards `X-User-Id` (and optionally
`X-User-Email`) together with `X-Internal-Key`. When INTERNAL_API_KEY is set, identity headers without
the matching key are ignored, so a browser cannot impersonate a user by calling the API directly.
"""
from __future__ import annotations

import hmac
import json
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import List, Literal, Optional

from fastapi import Body, FastAPI, Header, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware

from . import db, ml, pipeline
from .engines import chat as chat_engine
from .engines import optimise as optimise_engine
from .engines import gemini
from .engines import memory as mem
from .engines import score as score_engine
from .engines import whatif_parse
from .engines.carbon import FACTORS
from .engines.explain import llm_enabled
from .engines.savings import CATALOGUE
from .models import MemoryUpdate, PortfolioRow, PropertyInput, PropertyReport, WhatIfRequest

REPORTS = Path(__file__).resolve().parents[1] / "reports"


@asynccontextmanager
async def lifespan(_app):
    """Load every model once, then build the portfolio ranking in the background (it scores ~160 homes)."""
    if ml.available():
        pipeline.assess(pipeline.load_samples()[0], use_llm=False)
        threading.Thread(target=pipeline.portfolio, daemon=True).start()
    yield


app = FastAPI(title="Green Home Score API", version="1.1.0", lifespan=lifespan,
              description="Lloyds PS2: Green Home Score and retrofit recommendation engine. "
                          "Models calculate; the LLM (Google Gemini) only explains.")

origins = [o.strip() for o in os.getenv("ALLOWED_ORIGINS", "*").split(",") if o.strip()]
app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET", "POST", "DELETE"], allow_headers=["*"])


# ------------------------------------------------------------------------------------------------
# identity + persistence helpers
# ------------------------------------------------------------------------------------------------
def _internal_ok(x_internal_key: Optional[str]) -> bool:
    """True when the caller is the trusted Next.js server. Locally an unset INTERNAL_API_KEY means
    'trust everything' (development); on Vercel, where /api/* is public, an unset key trusts nothing."""
    expected = os.getenv("INTERNAL_API_KEY", "").strip()
    if not expected:
        return not os.getenv("VERCEL")
    return hmac.compare_digest(expected, x_internal_key or "")


def _user(x_user_id: Optional[str], x_internal_key: Optional[str], x_user_email: Optional[str] = None) -> Optional[str]:
    if not x_user_id or not _internal_ok(x_internal_key):
        return None
    db.DB.submit(db.touch_user, x_user_id, x_user_email)
    return x_user_id


def _require_internal(x_internal_key: Optional[str]) -> None:
    """For endpoints that address any customer by id: only the trusted Next.js server may call them."""
    if not _internal_ok(x_internal_key):
        raise HTTPException(403, "Internal endpoint")


def _require_user(uid: Optional[str]) -> str:
    if not uid:
        raise HTTPException(401, "Sign in to use this endpoint")
    return uid


def _all_properties(uid: Optional[str]) -> List[dict]:
    props = pipeline.load_samples()
    if uid:
        try:
            props = db.list_saved_properties(uid) + props
        except Exception:
            pass
    return props


def _find(pid: str, uid: Optional[str]) -> dict:
    for p in _all_properties(uid):
        if p["property_id"] == pid:
            p = dict(p)
            if uid:
                p["customer_id"] = uid  # memory is per signed-in customer
            return p
    raise HTTPException(404, f"Property {pid} not found")


def _persist(report: dict, uid: Optional[str], scenario: Optional[List[str]], question: Optional[str], kind: str) -> None:
    if uid:
        db.DB.submit(db.save_report, report, uid, scenario, question)
    db.DB.submit(db.log_explanation, kind, {**report["explanation"]}, report["meta"]["report_id"], uid)


# ------------------------------------------------------------------------------------------------
# endpoints
# ------------------------------------------------------------------------------------------------
@app.get("/api/health")
def health():
    return {"status": "ok", "version": app.version, "models_loaded": ml.available(), "model_runtime": ml.BACKEND,
            "model_stack": "lightgbm+xgboost" if ml.stack_meta() else "lightgbm",
            "broken_model_files": ml.BROKEN_XGB,
            "llm_enabled": llm_enabled(), "llm_provider": gemini.PROVIDER, "llm_model": gemini.model_name(),
            "database": "neon" if db.DB.enabled else "local-json"}


@app.get("/api/properties")
def list_properties(source: Optional[str] = Query(None, description="'demo', 'epc' or 'mine'"),
                    x_user_id: Optional[str] = Header(None), x_internal_key: Optional[str] = Header(None)):
    return _list_homes(_user(x_user_id, x_internal_key), source)


def _list_homes(uid: Optional[str], source: Optional[str] = None) -> List[dict]:
    saved_ids = set()
    if uid:
        try:
            saved_ids = {p["property_id"] for p in db.list_saved_properties(uid)}
        except Exception:
            pass
    out = []
    for p in _all_properties(uid):
        kind = "mine" if p["property_id"] in saved_ids else ("epc" if p["property_id"].startswith("EPC-") else "demo")
        if source and source != kind:
            continue
        out.append({"property_id": p["property_id"], "label": p.get("display_name", p["property_id"]),
                    "property_type": p.get("property_type"), "region": p.get("region"),
                    "scenario": p.get("scenario_note"), "source": kind,
                    "epc_band": (p.get("energy_rating") or {}).get("band")})
    return out


@app.get("/api/properties/{pid}")
def get_property(pid: str, x_user_id: Optional[str] = Header(None), x_internal_key: Optional[str] = Header(None)):
    return _find(pid, _user(x_user_id, x_internal_key))


@app.delete("/api/properties/{pid}")
def delete_property(pid: str, x_user_id: Optional[str] = Header(None), x_internal_key: Optional[str] = Header(None)):
    uid = _require_user(_user(x_user_id, x_internal_key))
    db.delete_saved_property(uid, pid)
    return {"deleted": pid}


@app.get("/api/properties/{pid}/report", response_model=PropertyReport)
def property_report(pid: str, question: Optional[str] = None,
                    budget_gbp: Optional[float] = Query(None, ge=0, description="Make the plan the best package within this budget"),
                    x_user_id: Optional[str] = Header(None), x_internal_key: Optional[str] = Header(None)):
    uid = _user(x_user_id, x_internal_key)
    report = pipeline.assess(_find(pid, uid), question=question, budget_gbp=budget_gbp)
    _persist(report, uid, None, question, "explain")
    return report


@app.post("/api/assess", response_model=PropertyReport)
def assess(prop: PropertyInput, save: bool = Query(False, description="Save this home to the signed-in user's list"),
           label: Optional[str] = Query(None),
           budget_gbp: Optional[float] = Query(None, ge=0, description="Make the plan the best package within this budget"),
           x_user_id: Optional[str] = Header(None), x_internal_key: Optional[str] = Header(None)):
    uid = _user(x_user_id, x_internal_key)
    p = prop.model_dump()
    if uid:
        p["customer_id"] = uid
        if save:
            try:
                db.save_property(uid, {**p, "display_name": label or p["property_id"]}, label)
            except db.OneHomeOnly as e:
                raise HTTPException(409, str(e))
    report = pipeline.assess(p, budget_gbp=budget_gbp)
    _persist(report, uid, None, None, "explain")
    return report


@app.post("/api/whatif", response_model=PropertyReport)
def whatif(req: WhatIfRequest, x_user_id: Optional[str] = Header(None), x_internal_key: Optional[str] = Header(None)):
    """What-if = full re-run of every engine for the proposed scenario, then the LLM explains the new numbers.
    Send `retrofits` explicitly, or only a `question` and the scenario is parsed from it (ids only, never numbers)."""
    uid = _user(x_user_id, x_internal_key)
    if req.property is not None:
        prop = req.property.model_dump()
        if uid:
            prop["customer_id"] = uid
    elif req.property_id:
        prop = _find(req.property_id, uid)
    else:
        raise HTTPException(422, "Send property_id or property")
    if req.retrofits is None and not req.question:
        raise HTTPException(422, "Send retrofits or a question")
    parsed = None
    if req.retrofits is None:
        base = pipeline.assess(prop, use_llm=False, optimise_packages=False)
        feasible = [r["retrofit_id"] for r in base["recommendations"]]
        parsed = whatif_parse.parse(req.question, base["package"]["retrofits"], feasible)
        scenario = parsed["scenario"]
        db.DB.submit(db.log_explanation, "parse",
                     {"generator": parsed["parser"], "model": parsed.get("model"), "provider": gemini.PROVIDER if parsed["parser"] == "llm" else None,
                      "latency_ms": parsed.get("latency_ms"), "question": req.question, "attempts": [{"error": parsed.get("error")}] if parsed.get("error") else []},
                     None, uid)
        if not parsed["understood"]:  # the what-if box only takes what-if questions ("ok", greetings, facts -> refused)
            raise HTTPException(422, parsed.get("message") or whatif_parse.NOT_A_WHATIF)
    else:
        scenario = req.retrofits
    report = pipeline.assess(prop, scenario=scenario, question=req.question,
                             scenario_notes=(parsed or {}).get("notes"))
    report["scenario"] = {**(parsed or {"parser": "explicit", "mode": "only", "retrofit_ids": scenario, "understood": True}),
                          "scenario": scenario, "description": whatif_parse.describe(scenario)}
    _persist(report, uid, scenario, req.question, "whatif")
    return report


@app.get("/api/properties/{pid}/packages")
def property_packages(pid: str,
                      budget_gbp: Optional[float] = Query(None, ge=0, description="Only packages whose mid net cost fits"),
                      include_grants: bool = Query(True, description="Net eligible grants (Boiler Upgrade Scheme) off the cost"),
                      min_suitability: Literal["Low", "Medium", "High"] = Query("Low", description="Leave out weaker measures"),
                      x_user_id: Optional[str] = Header(None), x_internal_key: Optional[str] = Header(None)):
    """Budget-aware multi-objective ranking of retrofit PACKAGES (every combination of the feasible upgrades,
    simulated with interactions). No AI involved. Without budget_gbp, the customer's saved budget is used."""
    r = pipeline.assess(_find(pid, _user(x_user_id, x_internal_key)), use_llm=False, budget_gbp=budget_gbp,
                        include_grants=include_grants, min_suitability=min_suitability)
    if r["packages"] is None:
        raise HTTPException(422, "Packages need an energy baseline (more meter readings or home details).")
    return {"property_id": pid, "score": r["green_home_score"]["score"], "plan": r["package"]["retrofits"],
            "plan_basis": r["package"]["basis"], **r["packages"]}


@app.get("/api/whatif/suggestions/{pid}")
def whatif_suggestions(pid: str, x_user_id: Optional[str] = Header(None), x_internal_key: Optional[str] = Header(None)):
    base = pipeline.assess(_find(pid, _user(x_user_id, x_internal_key)), use_llm=False, optimise_packages=False)
    return {"questions": whatif_parse.suggest_questions([r["retrofit_id"] for r in base["recommendations"]])}


@app.get("/api/portfolio", response_model=List[PortfolioRow])
def portfolio(only_poor: bool = Query(False), limit: Optional[int] = Query(None, ge=1, le=500)):
    return pipeline.portfolio(only_poor, limit)


@app.get("/api/retrofits")
def retrofits():
    return list(CATALOGUE.values())


@app.get("/api/methodology")
def methodology():
    return {"weights": score_engine.WEIGHTS, "labels": score_engine.LABELS,
            "classification_bands": score_engine.CLASS_BANDS,
            "mappings": {"epc_band_midpoint": score_engine.BAND_MIDPOINT,
                         "intensity_anchors_kwh_m2": [score_engine.INTENSITY_BEST, score_engine.INTENSITY_WORST],
                         "loft_points": score_engine.LOFT_POINTS, "wall_points": score_engine.WALL_POINTS,
                         "roof_wall_share": [score_engine.ROOF_SHARE, score_engine.WALL_SHARE],
                         "heating_seasonal_efficiency": score_engine.SEASONAL_EFFICIENCY,
                         "heating_carbon_worst_anchor": score_engine.CARBON_WORST,
                         "glazing_points": score_engine.GLAZING_POINTS, "control_points": score_engine.CONTROL_POINTS},
            "emission_factors": FACTORS, "retrofit_catalogue": list(CATALOGUE.values()),
            "package_optimiser": {"method": "exhaustive search over every combination of the feasible upgrades "
                                            f"(beam search above {optimise_engine.EXHAUSTIVE_MAX} measures)",
                                  "objectives": ["net installation cost", "electricity and gas kWh saved",
                                                 "CO2e cut", "yearly bill saving", "Green Home Score after",
                                                 "suitability"],
                                  "weights": optimise_engine.WEIGHTS, "suitability_factor": optimise_engine.SUIT_FACTOR,
                                  "unit_rates_gbp_per_kwh": optimise_engine.RATES,
                                  "unit_rates_source": optimise_engine.MONEY["unit_rates_source"],
                                  "grants": optimise_engine.MONEY["grants"]},
            "methods": pipeline.METHODS, "model_runtime": ml.BACKEND,
            "llm": {"provider": gemini.PROVIDER, "model": gemini.model_name(),
                    "enabled": llm_enabled(),
                    "guard": "every number in the text must match a number in the computed report; one retry, then template"}}


@app.get("/api/metrics")
def metrics():
    """Held-out evaluation results written by the training scripts (reports/*.json), plus live LLM grounding stats."""
    out = {}
    for f in sorted(REPORTS.glob("*.json")):
        out[f.stem] = json.loads(f.read_text(encoding="utf-8"))
    try:
        out["llm_live"] = db.llm_stats()
    except Exception:
        out["llm_live"] = {}
    return out


@app.get("/api/me/memory")
def my_memory(x_user_id: Optional[str] = Header(None), x_internal_key: Optional[str] = Header(None)):
    return mem.get(_require_user(_user(x_user_id, x_internal_key)))


@app.post("/api/me/memory")
def update_my_memory(upd: MemoryUpdate, x_user_id: Optional[str] = Header(None), x_internal_key: Optional[str] = Header(None)):
    uid = _require_user(_user(x_user_id, x_internal_key))
    out = mem.update(uid, upd.model_dump())
    pipeline.clear_portfolio_cache(uid)
    return out


@app.post("/api/me/memory/reset")
def reset_my_memory(x_user_id: Optional[str] = Header(None), x_internal_key: Optional[str] = Header(None)):
    return mem.reset(_require_user(_user(x_user_id, x_internal_key)))


@app.get("/api/me/history")
def my_history(limit: int = Query(50, ge=1, le=200),
               x_user_id: Optional[str] = Header(None), x_internal_key: Optional[str] = Header(None)):
    uid = _require_user(_user(x_user_id, x_internal_key))
    try:
        return db.list_reports(uid, limit)
    except Exception as e:
        raise HTTPException(503, f"History unavailable: {type(e).__name__}")


@app.get("/api/me/history/{report_id}")
def my_history_item(report_id: str, x_user_id: Optional[str] = Header(None), x_internal_key: Optional[str] = Header(None)):
    r = db.get_report(_require_user(_user(x_user_id, x_internal_key)), report_id)
    if r is None:
        raise HTTPException(404, "Report not found")
    return r


@app.get("/api/db/status")
def db_status(x_internal_key: Optional[str] = Header(None)):
    _require_internal(x_internal_key)  # reveals the database host and table groups: Next.js server only
    return db.status()


# kept for scripts and tests that address memory by customer id directly
@app.get("/api/memory/{customer_id}")
def get_memory(customer_id: str, x_internal_key: Optional[str] = Header(None)):
    _require_internal(x_internal_key)
    return mem.get(customer_id)


@app.post("/api/memory/{customer_id}")
def update_memory(customer_id: str, upd: MemoryUpdate, x_internal_key: Optional[str] = Header(None)):
    _require_internal(x_internal_key)
    out = mem.update(customer_id, upd.model_dump())
    pipeline.clear_portfolio_cache(customer_id)
    return out


# ------------------------------------------------------------------------------------------------
# Home assistant chat (Gemini + user-scoped Neon tools) and the same tools over MCP
# ------------------------------------------------------------------------------------------------
def _chat_ctx(uid: str, email: Optional[str], property_id: Optional[str] = None) -> chat_engine.Ctx:
    """Assistant context = the customer's ONE home, whatever page they have open (property_id is ignored).
    Tools cannot open any other home, including the public example homes."""
    home = db.my_home(uid)
    home_id = home["property_id"] if home else None

    def find(pid: str) -> dict:
        if not home_id or pid != home_id:
            raise HTTPException(404, "The assistant can only look at your own home")
        return _find(pid, uid)

    def homes() -> List[dict]:
        return [h for h in _list_homes(uid, "mine") if h["property_id"] == home_id]

    return chat_engine.Ctx(uid, email, home_id, find=find, list_homes=homes)


@app.post("/api/chat")
def chat(body: dict = Body(...), x_user_id: Optional[str] = Header(None), x_internal_key: Optional[str] = Header(None),
         x_user_email: Optional[str] = Header(None)):
    """{message, history: [{role: user|assistant, text}], property_id} -> {reply, tables, charts, tools_used, guard}."""
    uid = _require_user(_user(x_user_id, x_internal_key, x_user_email))
    history = [h for h in (body.get("history") or []) if isinstance(h, dict)]
    out = chat_engine.chat(str(body.get("message") or ""), history,
                           _chat_ctx(uid, x_user_email, body.get("property_id") or None))
    db.DB.submit(db.log_explanation, "chat",
                 {"generator": "llm" if out.get("model") else "guard", "model": out.get("model"),
                  "provider": gemini.PROVIDER if out.get("model") else None, "latency_ms": out.get("latency_ms"),
                  "question": str(body.get("message") or "")[:500],
                  "grounding": {"grounded_pct": out["guard"].get("grounded_pct"),
                                "numbers_found": out["guard"].get("numbers_found"), "unsupported": []},
                  "attempts": [{"tools": out.get("tools_used"), "in_scope": out["guard"].get("in_scope")}]},
                 None, uid)
    return out


@app.post("/api/mcp")
def mcp(rpc: dict = Body(...), x_user_id: Optional[str] = Header(None), x_internal_key: Optional[str] = Header(None),
        x_user_email: Optional[str] = Header(None)):
    """Minimal MCP server over JSON-RPC 2.0 (initialize, tools/list, tools/call) exposing the read-only,
    user-scoped Neon tools. Internal only: needs INTERNAL_API_KEY plus the user id the tools are scoped to."""
    _require_internal(x_internal_key)
    uid = _require_user(_user(x_user_id, x_internal_key, x_user_email))
    rid, method, params = rpc.get("id"), rpc.get("method"), rpc.get("params") or {}

    def ok(result):
        return {"jsonrpc": "2.0", "id": rid, "result": result}

    if method == "initialize":
        return ok({"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                   "serverInfo": {"name": "greenhome-neon", "version": app.version}})
    if method == "tools/list":
        return ok({"tools": chat_engine.TOOLS})
    if method == "tools/call":
        ctx = _chat_ctx(uid, x_user_email, params.get("arguments", {}).get("property_id"))
        res = chat_engine.call_tool(params.get("name", ""), params.get("arguments") or {}, ctx)
        err = "error" in (res["data"] if isinstance(res["data"], dict) else {})
        return ok({"content": [{"type": "text", "text": json.dumps(res["data"], ensure_ascii=False, default=str)}],
                   "structuredContent": {"tables": res["tables"], "charts": res.get("charts", [])}, "isError": err})
    return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32601, "message": f"Method not found: {method}"}}



# ------------------------------------------------------------------------------------------------
# My home: retrofit tracker, 3D state, gamified score, neighbourhood leaderboards (signed-in owner only)
# ------------------------------------------------------------------------------------------------
from .engines import myhome  # noqa: E402


def _owner_call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except myhome.NotYourHome as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(422, str(e))


@app.get("/api/me/homes")
def my_homes(x_user_id: Optional[str] = Header(None), x_internal_key: Optional[str] = Header(None)):
    uid = _require_user(_user(x_user_id, x_internal_key))
    scores = {(g["property_id"]): g for g in db.list_game_scores() if g["user_id"] == uid}
    return [{"property_id": p["property_id"], "label": p.get("display_name") or p["property_id"],
             "property_type": p.get("property_type"), "region": p.get("region"),
             "postcode_district": p.get("postcode_district"),
             "points": (scores.get(p["property_id"]) or {}).get("points"),
             "level": (scores.get(p["property_id"]) or {}).get("level")} for p in ([db.my_home(uid)] if db.my_home(uid) else [])]


@app.get("/api/me/homes/{pid}")
def my_home(pid: str, x_user_id: Optional[str] = Header(None), x_internal_key: Optional[str] = Header(None)):
    return _owner_call(myhome.dashboard, _require_user(_user(x_user_id, x_internal_key)), pid)


@app.post("/api/me/homes/{pid}/retrofits")
def apply_retrofit(pid: str, body: dict = Body(...), x_user_id: Optional[str] = Header(None),
                   x_internal_key: Optional[str] = Header(None)):
    """{retrofit_id, applied_on?: YYYY-MM-DD, cost_gbp?, notes?} -> refreshed My home dashboard."""
    uid = _require_user(_user(x_user_id, x_internal_key))
    cost = body.get("cost_gbp")
    # tracked in home.applied_retrofits only: writing it to customer memory as "completed" would make the engines
    # treat it as infeasible and drop it from the very scenario that scores it
    return _owner_call(myhome.apply, uid, pid, str(body.get("retrofit_id") or ""), body.get("applied_on") or None,
                       float(cost) if cost not in (None, "") else None, body.get("notes"))


@app.delete("/api/me/homes/{pid}/retrofits/{retrofit_id}")
def undo_retrofit(pid: str, retrofit_id: str, x_user_id: Optional[str] = Header(None),
                  x_internal_key: Optional[str] = Header(None)):
    return _owner_call(myhome.undo, _require_user(_user(x_user_id, x_internal_key)), pid, retrofit_id)


@app.get("/api/me/leaderboard")
def my_leaderboard(property_id: Optional[str] = Query(None), scope: Optional[str] = Query(None),
                   x_user_id: Optional[str] = Header(None), x_internal_key: Optional[str] = Header(None)):
    uid = _require_user(_user(x_user_id, x_internal_key))
    if not property_id:
        home = db.my_home(uid)
        property_id = home["property_id"] if home else None
    return _owner_call(myhome.leaderboard, uid, property_id, scope=scope)


# ------------------------------------------------------------------------------------------------
# Voice (Vapi): assistant config for the signed-in user, and the tool webhook Vapi calls during a call
# ------------------------------------------------------------------------------------------------
from .engines import voice  # noqa: E402


@app.get("/api/me/voice/config")
def voice_config(property_id: Optional[str] = Query(None), x_user_id: Optional[str] = Header(None),
                 x_internal_key: Optional[str] = Header(None), x_user_email: Optional[str] = Header(None)):
    """Vapi assistant config (no secrets) with the same context and rules as the text assistant."""
    uid = _require_user(_user(x_user_id, x_internal_key, x_user_email))
    try:
        return voice.assistant_config(_chat_ctx(uid, x_user_email, property_id or None))
    except RuntimeError as e:
        raise HTTPException(503, str(e))


@app.post("/api/voice/tools")
def voice_tools(payload: dict = Body(...), t: str = Query(..., description="signed voice token")):
    """Called by Vapi's servers (not the browser). The signed token scopes every tool to one user and home."""
    try:
        claims = voice.verify_token(t)
    except PermissionError as e:
        raise HTTPException(401, str(e))
    return voice.handle_tool_calls(payload, _chat_ctx(claims["u"], None, claims.get("p")))


@app.post("/api/me/homes/{pid}/simulate")
def simulate_home(pid: str, body: dict = Body(...), x_user_id: Optional[str] = Header(None),
                  x_internal_key: Optional[str] = Header(None)):
    """Digital twin: {retrofits: [...]} -> today vs proposed, recomputed by the engines only (no AI)."""
    uid = _require_user(_user(x_user_id, x_internal_key))
    ids = [str(r) for r in (body.get("retrofits") or []) if isinstance(r, str)][:10]
    return _owner_call(myhome.simulate, uid, pid, ids)

