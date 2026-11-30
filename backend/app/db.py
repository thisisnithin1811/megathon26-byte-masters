"""Neon Postgres for the live app, with table groups created lazily, the first time they are needed.

Nothing is created up front. Each feature calls `ensure("<group>")` right before it first reads or
writes; the group's schema and tables are then created (idempotent DDL) and recorded in
`ops.table_groups`, so you can see which groups exist and when they appeared (GET /api/db/status).

  group    created when                         tables
  ops      the first time any group is needed   ops.table_groups
  app      a signed-in user first calls the API app.users, app.saved_properties
  engine   the first report is saved            engine.reports
  mem      customer memory is first touched     mem.customer_memory, mem.events
  llm      the first explanation is logged      llm.explanations

The offline training pipeline (src/greenhome, Alembic migrations sNN_*) uses the same incremental
rule for its own stage tables.

Transport (DB_TRANSPORT):
  http (default)  Neon's SQL-over-HTTPS endpoint on port 443 (the protocol of Neon's serverless driver).
                  Works on networks that block PostgreSQL's port 5432, e.g. campus Wi-Fi.
  tcp             pg8000 (pure Python Postgres wire protocol, no native libpq DLL) on port 5432.
Without DATABASE_URL, or while Neon is unreachable (circuit breaker), the same functions use local JSON
files, so the API always runs.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
import logging
import os
import ssl
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional
from urllib.parse import unquote, urlsplit

log = logging.getLogger("greenhome.db")
_PARAM = re.compile(r"(?<!:):([a-zA-Z_][a-zA-Z0-9_]*)")


def _pg_text(v: Any) -> Optional[str]:
    """Render one parameter as Postgres text input (the HTTP API sends untyped text parameters)."""
    if v is None:
        return None
    if isinstance(v, bool):
        return "t" if v else "f"
    if isinstance(v, (list, tuple)):
        return "{" + ",".join('"' + str(x).replace("\\", "\\\\").replace('"', '\\"') + '"' for x in v) + "}"
    if isinstance(v, datetime):
        return v.isoformat()
    return str(v)


def _parse_text_array(s: str) -> List[str]:
    inner = s[1:-1]
    if not inner:
        return []
    return [x[1:-1].replace('\\"', '"') if x.startswith('"') else x for x in re.findall(r'"(?:[^"\\]|\\.)*"|[^,]+', inner)]


def _decode(v: Any, type_id: int) -> Any:
    if v is None or not isinstance(v, str):
        return v
    if type_id in (20, 21, 23, 26):
        return int(v)
    if type_id in (700, 701, 1700):
        return float(v)
    if type_id == 16:
        return v in ("t", "true")
    if type_id in (114, 3802):
        return json.loads(v)
    if type_id in (1114, 1184):
        v = v.replace(" ", "T", 1)
        if re.search(r"[+-]\d\d$", v):
            v += ":00"
        return datetime.fromisoformat(v)
    if type_id in (1009, 1015):
        return _parse_text_array(v)
    return v


class _HttpConn:
    """pg8000.native-compatible `.run(sql, **params)` over Neon's HTTPS SQL endpoint."""

    def __init__(self, url: str, timeout: float):
        import httpx

        self.url = url
        self.endpoint = f"https://{urlsplit(url).hostname}/sql"
        self.client = httpx.Client(timeout=timeout, headers={"Neon-Connection-String": url, "Neon-Array-Mode": "true"})

    def run(self, sql: str, **params) -> List[List[Any]]:
        names: List[str] = []

        def repl(m: "re.Match") -> str:
            names.append(m.group(1))
            return f"${len(names)}"

        query = _PARAM.sub(repl, sql)
        r = self.client.post(self.endpoint, json={"query": query, "params": [_pg_text(params[n]) for n in names]})
        if r.status_code != 200:
            try:
                msg = r.json().get("message", r.text)
            except ValueError:
                msg = r.text
            raise RuntimeError(f"Neon HTTP {r.status_code}: {msg[:300]}")
        data = r.json()
        types = [f.get("dataTypeID", 25) for f in data.get("fields", [])]
        self.columns = [{"name": f.get("name")} for f in data.get("fields", [])]  # same shape as pg8000's .columns
        return [[_decode(v, t) for v, t in zip(row, types)] for row in data.get("rows", [])]

    def close(self) -> None:
        self.client.close()
# Local JSON fallback (no DATABASE_URL, or Neon unreachable). On Vercel only /tmp is writable.
LOCAL = (Path("/tmp") if os.getenv("VERCEL") else Path(__file__).resolve().parent / "data") / "local_store.json"
_LOCAL_LOCK = threading.Lock()


def _local_load() -> Dict:
    data = json.loads(LOCAL.read_text(encoding="utf-8")) if LOCAL.exists() else {}
    for k in ("saved_properties", "reports", "applied", "game"):
        data.setdefault(k, {})
    return data


def _local_save(data: Dict) -> None:
    LOCAL.write_text(json.dumps(data, ensure_ascii=False, default=str), encoding="utf-8")

GROUPS: Dict[str, List[str]] = {
    "ops": [
        "create schema if not exists ops",
        """create table if not exists ops.table_groups (
             group_name text primary key,
             tables text[] not null,
             ddl_sha256 text not null,
             created_at timestamptz not null default now())""",
    ],
    "app": [
        "create schema if not exists app",
        """create table if not exists app.users (
             user_id text primary key,
             email text,
             first_seen timestamptz not null default now(),
             last_seen timestamptz not null default now(),
             n_requests integer not null default 0)""",
        """create table if not exists app.saved_properties (
             user_id text not null,
             property_id text not null,
             label text,
             input jsonb not null,
             created_at timestamptz not null default now(),
             updated_at timestamptz not null default now(),
             primary key (user_id, property_id))""",
    ],
    "engine": [
        "create schema if not exists engine",
        """create table if not exists engine.reports (
             report_id text primary key,
             user_id text,
             property_id text not null,
             is_whatif boolean not null default false,
             scenario jsonb,
             question text,
             score integer not null,
             classification text not null,
             score_after integer,
             improvement_potential_pct double precision,
             elec_saving_kwh double precision,
             gas_saving_kwh double precision,
             carbon_t_co2e double precision,
             value_low_gbp double precision,
             value_high_gbp double precision,
             generator text,
             report jsonb not null,
             created_at timestamptz not null default now())""",
        "create index if not exists ix_reports_user on engine.reports (user_id, created_at desc)",
        "create index if not exists ix_reports_property on engine.reports (property_id, created_at desc)",
    ],
    "mem": [
        "create schema if not exists mem",
        """create table if not exists mem.customer_memory (
             customer_id text primary key,
             rejected_retrofits jsonb not null default '[]'::jsonb,
             constraints jsonb,
             completed_retrofits jsonb not null default '[]'::jsonb,
             notes jsonb not null default '[]'::jsonb,
             updated_at timestamptz not null default now())""",
        """create table if not exists mem.events (
             id bigserial primary key,
             customer_id text not null,
             kind text not null,
             payload jsonb not null,
             created_at timestamptz not null default now())""",
        "create index if not exists ix_mem_events_customer on mem.events (customer_id, created_at)",
    ],
    "home": [
        "create schema if not exists home",
        """create table if not exists home.applied_retrofits (
             user_id text not null,
             property_id text not null,
             retrofit_id text not null,
             applied_on date,
             cost_gbp double precision,
             notes text,
             created_at timestamptz not null default now(),
             primary key (user_id, property_id, retrofit_id))""",
        """create table if not exists home.game_scores (
             user_id text not null,
             property_id text not null,
             district text,
             region text,
             points integer not null,
             level text not null,
             retrofits_applied integer not null,
             score_baseline integer,
             score_now integer,
             carbon_saved_kg double precision,
             kwh_saved double precision,
             badges jsonb not null default '[]'::jsonb,
             updated_at timestamptz not null default now(),
             primary key (user_id, property_id))""",
        "create index if not exists ix_game_district on home.game_scores (district, points desc)",
        "create index if not exists ix_game_region on home.game_scores (region, points desc)",
        "alter table home.game_scores add column if not exists property_type text",
    ],
    "llm": [
        "create schema if not exists llm",
        """create table if not exists llm.explanations (
             id bigserial primary key,
             report_id text,
             user_id text,
             kind text not null,
             provider text,
             model text,
             generator text not null,
             grounded_pct double precision,
             numbers_found integer,
             unsupported jsonb,
             attempts jsonb,
             latency_ms integer,
             question text,
             created_at timestamptz not null default now())""",
    ],
}


def _tables(group: str) -> List[str]:
    out = []
    for ddl in GROUPS[group]:
        s = " ".join(ddl.split())
        if s.startswith("create table if not exists "):
            out.append(s.split()[5])
    return out


class _DB:
    def __init__(self) -> None:
        self.url = os.getenv("DATABASE_URL", "").strip()
        self._conn = None
        self._lock = threading.RLock()
        self._ready: set = set()
        self.last_error: Optional[str] = None
        self.down_until = 0.0  # circuit breaker: after a connection failure, use local JSON for a while
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="db")

    @property
    def enabled(self) -> bool:
        return bool(self.url)

    @property
    def cooling_down(self) -> bool:
        return time.time() < self.down_until

    def _mark_down(self, e: Exception) -> None:
        self.down_until = time.time() + float(os.getenv("DB_RETRY_AFTER_S", "120"))
        log.warning("Neon unreachable (%s); using local JSON for %ss", type(e).__name__, os.getenv("DB_RETRY_AFTER_S", "120"))

    @property
    def transport(self) -> str:
        return os.getenv("DB_TRANSPORT", "http").strip().lower()

    def _connect(self):
        if self.transport == "http":
            return _HttpConn(self.url, float(os.getenv("DB_CONNECT_TIMEOUT_S", "8")) + 7)
        import pg8000.native

        u = urlsplit(self.url)
        ctx = ssl.create_default_context()
        return pg8000.native.Connection(
            user=unquote(u.username or ""), password=unquote(u.password or ""), host=u.hostname,
            port=u.port or 5432, database=(u.path or "/neondb").lstrip("/"), ssl_context=ctx, timeout=float(os.getenv("DB_CONNECT_TIMEOUT_S", "8")),
            application_name="greenhome-api")

    def run(self, sql: str, **params) -> List[List[Any]]:
        """Run one statement; reconnects once if Neon closed an idle connection."""
        with self._lock:
            for attempt in (1, 2):
                if self.cooling_down:
                    raise ConnectionError("Neon unreachable recently; retrying later")
                try:
                    if self._conn is None:
                        try:
                            self._conn = self._connect()
                        except Exception as e:
                            self._mark_down(e)
                            raise
                    rows = self._conn.run(sql, **params) or []
                    self.last_columns = [c["name"] for c in (getattr(self._conn, "columns", None) or [])]
                    return rows
                except Exception as e:
                    if type(e).__module__.startswith("httpx") and attempt == 2:
                        self._mark_down(e)  # network failure on the HTTPS transport
                    self.last_error = f"{type(e).__name__}: {e}"
                    try:
                        if self._conn is not None:
                            self._conn.close()
                    except Exception:
                        pass
                    self._conn = None
                    if attempt == 2 or "syntax" in str(e).lower():
                        raise
        return []

    def ensure(self, group: str) -> bool:
        """Create a table group the first time it is needed. Returns False when the DB is off or down."""
        if not self.enabled or self.cooling_down:
            return False
        if group in self._ready:
            return True
        with self._lock:
            if group in self._ready:
                return True
            try:
                if group != "ops":
                    self.ensure("ops")
                for ddl in GROUPS[group]:
                    self.run(ddl)
                sha = hashlib.sha256("\n".join(GROUPS[group]).encode()).hexdigest()
                tables = _tables(group)
                self.run("insert into ops.table_groups (group_name, tables, ddl_sha256) values (:g, :t, :s) "
                         "on conflict (group_name) do update set tables = excluded.tables, ddl_sha256 = excluded.ddl_sha256",
                         g=group, t=tables, s=sha)
                self._ready.add(group)
                log.info("table group ready: %s %s", group, tables)
                return True
            except Exception as e:
                self.last_error = f"{type(e).__name__}: {e}"
                log.warning("could not create table group %s: %s", group, e)
                return False

    def submit(self, fn, *args, **kwargs) -> None:
        """Fire-and-forget write, so saving never slows a report down (Neon, or the local JSON fallback).
        On Vercel the function can be frozen as soon as the response is sent, so writes run inline there."""
        if os.getenv("VERCEL"):
            try:
                fn(*args, **kwargs)
            except Exception as e:
                self.last_error = f"{type(e).__name__}: {e}"
                log.warning("DB write failed: %s", e)
            return

        def _safe():
            try:
                fn(*args, **kwargs)
            except Exception as e:
                self.last_error = f"{type(e).__name__}: {e}"
                log.warning("background DB write failed: %s", e)

        self.pool.submit(_safe)


DB = _DB()


def jd(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, default=str)


# ----------------------------------------------------------------------------------------------
# app group
# ----------------------------------------------------------------------------------------------
def touch_user(user_id: str, email: Optional[str] = None) -> None:
    if DB.ensure("app"):
        DB.run("insert into app.users (user_id, email) values (:u, :e) on conflict (user_id) do update "
               "set last_seen = now(), n_requests = app.users.n_requests + 1, email = coalesce(excluded.email, app.users.email)",
               u=user_id, e=email)


_SAVED_CACHE: Dict[str, List[Dict]] = {}  # per-user saved homes; refreshed on save/delete (avoids a Neon round trip per report)


class OneHomeOnly(ValueError):
    """Each customer has exactly one My home: a second, different home is rejected (edit the existing one)."""


def my_home(user_id: str) -> Optional[Dict]:
    """The customer's single home (if older data still holds several, the one with the most progress)."""
    homes = list_saved_properties(user_id)
    if len(homes) <= 1:
        return homes[0] if homes else None
    return pick_home_to_keep(user_id, homes)


def pick_home_to_keep(user_id: str, homes: List[Dict]) -> Dict:
    """Most retrofits applied, then most green points, then most recently saved (homes come newest first)."""
    scores = {g["property_id"]: g for g in list_game_scores(limit=10000) if g["user_id"] == user_id}

    def rank(ih):
        i, h = ih
        g = scores.get(h["property_id"]) or {}
        return (-(g.get("retrofits_applied") or 0), -(g.get("points") or 0), i)
    return min(enumerate(homes), key=rank)[1]


def save_property(user_id: str, prop: Dict, label: Optional[str]) -> None:
    current = my_home(user_id)
    if current and current["property_id"] != prop["property_id"]:
        raise OneHomeOnly("You already have a home saved. Update it instead of adding another.")
    _SAVED_CACHE.pop(user_id, None)
    if not DB.ensure("app"):
        with _LOCAL_LOCK:
            data = _local_load()
            mine = [p for p in data["saved_properties"].get(user_id, []) if p["property_id"] != prop["property_id"]]
            data["saved_properties"][user_id] = [{**prop, "display_name": label or prop["property_id"]}] + mine
            _local_save(data)
        return
    if DB.ensure("app"):
        DB.run("insert into app.saved_properties (user_id, property_id, label, input) values (:u, :p, :l, cast(:i as jsonb)) "
               "on conflict (user_id, property_id) do update set label = excluded.label, input = excluded.input, updated_at = now()",
               u=user_id, p=prop["property_id"], l=label, i=jd(prop))


def list_saved_properties(user_id: str) -> List[Dict]:
    if user_id in _SAVED_CACHE:
        return [dict(p) for p in _SAVED_CACHE[user_id]]
    out = _list_saved_properties(user_id)
    _SAVED_CACHE[user_id] = out
    return [dict(p) for p in out]


def _list_saved_properties(user_id: str) -> List[Dict]:
    if not DB.ensure("app"):
        return list(_local_load()["saved_properties"].get(user_id, []))
    rows = DB.run("select input, label from app.saved_properties where user_id = :u order by updated_at desc", u=user_id)
    out = []
    for inp, label in rows:
        p = inp if isinstance(inp, dict) else json.loads(inp)
        p["display_name"] = label or p.get("display_name") or p["property_id"]
        out.append(p)
    return out


def remove_home_completely(user_id: str, property_id: str) -> None:
    """Delete a saved home and everything tied to it (tracker, score, report history)."""
    delete_saved_property(user_id, property_id)
    if DB.ensure("home"):
        DB.run("delete from home.applied_retrofits where user_id = :u and property_id = :p", u=user_id, p=property_id)
        DB.run("delete from home.game_scores where user_id = :u and property_id = :p", u=user_id, p=property_id)
    if DB.ensure("engine"):
        DB.run("delete from engine.reports where user_id = :u and property_id = :p", u=user_id, p=property_id)
    if not DB.enabled or DB.cooling_down:
        with _LOCAL_LOCK:
            data = _local_load()
            key = f"{user_id}|{property_id}"
            data["applied"].pop(key, None)
            data["game"].pop(key, None)
            data["reports"][user_id] = [r for r in data["reports"].get(user_id, []) if r.get("property_id") != property_id]
            _local_save(data)


def prune_to_one_home(user_id: str) -> List[str]:
    """Keep the customer's single home (pick_home_to_keep) and delete any others. Returns deleted ids."""
    homes = list_saved_properties(user_id)
    if len(homes) <= 1:
        return []
    keep = pick_home_to_keep(user_id, homes)["property_id"]
    gone = [h["property_id"] for h in homes if h["property_id"] != keep]
    for pid in gone:
        remove_home_completely(user_id, pid)
    _SAVED_CACHE.pop(user_id, None)
    return gone


def delete_saved_property(user_id: str, property_id: str) -> None:
    _SAVED_CACHE.pop(user_id, None)
    if not DB.ensure("app"):
        with _LOCAL_LOCK:
            data = _local_load()
            data["saved_properties"][user_id] = [p for p in data["saved_properties"].get(user_id, []) if p["property_id"] != property_id]
            _local_save(data)
        return
    if DB.ensure("app"):
        DB.run("delete from app.saved_properties where user_id = :u and property_id = :p", u=user_id, p=property_id)


# ----------------------------------------------------------------------------------------------
# engine group
# ----------------------------------------------------------------------------------------------
def _summary(report: Dict, user_id: Optional[str], scenario: Optional[List[str]], question: Optional[str]) -> Dict:
    pv, sv = report["property_value"], report["package"]["savings"]
    return {"report_id": report["meta"]["report_id"], "property_id": report["meta"]["property_id"],
            "is_whatif": scenario is not None, "scenario": scenario, "question": question,
            "score": report["green_home_score"]["score"], "classification": report["green_home_score"]["classification"],
            "score_after": report["score_after"]["score"], "improvement_potential_pct": report["improvement_potential"]["pct"],
            "elec_saving_kwh": sv.get("electricity_kwh"), "gas_saving_kwh": sv.get("gas_kwh"),
            "carbon_t_co2e": report["carbon"]["total_t_co2e_yr"],
            "value_low_gbp": (pv.get("value_range_gbp") or {}).get("low"), "value_high_gbp": (pv.get("value_range_gbp") or {}).get("high"),
            "generator": report["explanation"]["generator"], "created_at": report["meta"]["generated_at"]}


def _record_key(r: Dict) -> tuple:
    kwh = (r.get("elec_saving_kwh") or 0) + (r.get("gas_saving_kwh") or 0)
    scen = r.get("scenario")
    if isinstance(scen, str):
        scen = json.loads(scen)
    return (r.get("property_id"), bool(r.get("is_whatif")), tuple(sorted(scen or [])), r.get("score"),
            r.get("score_after"), round(kwh), round(r.get("carbon_t_co2e") or 0, 2))


def _dedupe(rows: List[Dict]) -> List[Dict]:
    """Newest first in, newest first out: keep the most recent of each identical record."""
    seen, out = set(), []
    for r in rows:
        k = _record_key(r)
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def save_report(report: Dict, user_id: Optional[str], scenario: Optional[List[str]], question: Optional[str]) -> None:
    if not DB.ensure("engine"):
        if not user_id:
            return
        with _LOCAL_LOCK:
            data = _local_load()
            new = {**_summary(report, user_id, scenario, question), "report": report}
            rows = [r for r in data["reports"].get(user_id, []) if _record_key(r) != _record_key(new)]
            rows.insert(0, new)
            data["reports"][user_id] = rows[:60]  # local fallback keeps the latest 60 per user
            _local_save(data)
        return
    if not DB.ensure("engine"):
        return
    new = _summary(report, user_id, scenario, question)
    if user_id:
        same = [r for r in list_reports(user_id, 200, dedupe=False) if _record_key(r) == _record_key(new)]
        if same:
            DB.run("update engine.reports set created_at = now(), report = cast(:r as jsonb), question = :q, generator = :g "
                   "where report_id = :id and user_id = :u", r=jd(report), q=question,
                   g=report["explanation"]["generator"], id=same[0]["report_id"], u=user_id)
            return
    pv = report["property_value"]
    sv = report["package"]["savings"]
    DB.run(
        """insert into engine.reports (report_id, user_id, property_id, is_whatif, scenario, question, score, classification,
             score_after, improvement_potential_pct, elec_saving_kwh, gas_saving_kwh, carbon_t_co2e, value_low_gbp,
             value_high_gbp, generator, report)
           values (:rid, :u, :pid, :w, cast(:sc as jsonb), :q, :s, :c, :sa, :ip, :e, :g, :co2, :vl, :vh, :gen, cast(:r as jsonb))
           on conflict (report_id) do nothing""",
        rid=report["meta"]["report_id"], u=user_id, pid=report["meta"]["property_id"], w=scenario is not None,
        sc=jd(scenario) if scenario is not None else None, q=question,
        s=report["green_home_score"]["score"], c=report["green_home_score"]["classification"],
        sa=report["score_after"]["score"], ip=report["improvement_potential"]["pct"],
        e=sv.get("electricity_kwh"), g=sv.get("gas_kwh"), co2=report["carbon"]["total_t_co2e_yr"],
        vl=(pv.get("value_range_gbp") or {}).get("low"), vh=(pv.get("value_range_gbp") or {}).get("high"),
        gen=report["explanation"]["generator"], r=jd(report))


def list_reports(user_id: str, limit: int = 50, dedupe: bool = True) -> List[Dict]:
    if not DB.ensure("engine"):
        rows = [{k: v for k, v in r.items() if k != "report"} for r in _local_load()["reports"].get(user_id, [])]
        return (_dedupe(rows) if dedupe else rows)[:limit]
    rows = DB.run(
        """select report_id, property_id, is_whatif, scenario, question, score, classification, score_after,
                  improvement_potential_pct, elec_saving_kwh, gas_saving_kwh, carbon_t_co2e, value_low_gbp, value_high_gbp,
                  generator, created_at
           from engine.reports where user_id = :u order by created_at desc limit :n""", u=user_id,
        n=limit * 5 if dedupe else limit)  # repeats are collapsed below, so read a few more
    keys = ["report_id", "property_id", "is_whatif", "scenario", "question", "score", "classification", "score_after",
            "improvement_potential_pct", "elec_saving_kwh", "gas_saving_kwh", "carbon_t_co2e", "value_low_gbp",
            "value_high_gbp", "generator", "created_at"]
    out = []
    for r in rows:
        d = dict(zip(keys, r))
        d["created_at"] = d["created_at"].isoformat() if d["created_at"] else None
        if isinstance(d["scenario"], str):
            d["scenario"] = json.loads(d["scenario"])
        out.append(d)
    return (_dedupe(out) if dedupe else out)[:limit]


def get_report(user_id: str, report_id: str) -> Optional[Dict]:
    if not DB.ensure("engine"):
        return next((r["report"] for r in _local_load()["reports"].get(user_id, []) if r["report_id"] == report_id), None)
    rows = DB.run("select report from engine.reports where report_id = :r and user_id = :u", r=report_id, u=user_id)
    if not rows:
        return None
    r = rows[0][0]
    return r if isinstance(r, dict) else json.loads(r)


# ----------------------------------------------------------------------------------------------
# home group: retrofits a customer has applied to their own home, and the gamified score
# ----------------------------------------------------------------------------------------------
def _iso(v: Any) -> Any:
    return v.isoformat() if hasattr(v, "isoformat") else v


def list_applied(user_id: str, property_id: str) -> List[Dict]:
    if not DB.ensure("home"):
        return list(_local_load()["applied"].get(f"{user_id}|{property_id}", []))
    rows = DB.run("select retrofit_id, applied_on, cost_gbp, notes, created_at from home.applied_retrofits "
                  "where user_id = :u and property_id = :p order by applied_on nulls last, created_at",
                  u=user_id, p=property_id)
    return [{"retrofit_id": r, "applied_on": _iso(a), "cost_gbp": c, "notes": n, "created_at": _iso(t)}
            for r, a, c, n, t in rows]


def add_applied(user_id: str, property_id: str, retrofit_id: str, applied_on: Optional[str],
                cost_gbp: Optional[float], notes: Optional[str]) -> None:
    if not DB.ensure("home"):
        with _LOCAL_LOCK:
            data = _local_load()
            key = f"{user_id}|{property_id}"
            rows = [r for r in data["applied"].get(key, []) if r["retrofit_id"] != retrofit_id]
            rows.append({"retrofit_id": retrofit_id, "applied_on": applied_on, "cost_gbp": cost_gbp, "notes": notes,
                         "created_at": datetime.utcnow().isoformat(timespec="seconds")})
            data["applied"][key] = rows
            _local_save(data)
        return
    DB.run("insert into home.applied_retrofits (user_id, property_id, retrofit_id, applied_on, cost_gbp, notes) "
           "values (:u, :p, :r, cast(:a as date), :c, :n) "
           "on conflict (user_id, property_id, retrofit_id) do update set applied_on = excluded.applied_on, "
           "cost_gbp = excluded.cost_gbp, notes = excluded.notes",
           u=user_id, p=property_id, r=retrofit_id, a=applied_on, c=cost_gbp, n=notes)


def remove_applied(user_id: str, property_id: str, retrofit_id: str) -> None:
    if not DB.ensure("home"):
        with _LOCAL_LOCK:
            data = _local_load()
            key = f"{user_id}|{property_id}"
            data["applied"][key] = [r for r in data["applied"].get(key, []) if r["retrofit_id"] != retrofit_id]
            _local_save(data)
        return
    DB.run("delete from home.applied_retrofits where user_id = :u and property_id = :p and retrofit_id = :r",
           u=user_id, p=property_id, r=retrofit_id)


def upsert_game_score(row: Dict) -> None:
    if not DB.ensure("home"):
        with _LOCAL_LOCK:
            data = _local_load()
            data["game"][f"{row['user_id']}|{row['property_id']}"] = {
                **row, "updated_at": datetime.utcnow().isoformat(timespec="seconds")}
            _local_save(data)
        return
    DB.run("insert into home.game_scores (user_id, property_id, district, region, points, level, retrofits_applied, "
           "score_baseline, score_now, carbon_saved_kg, kwh_saved, badges, property_type) "
           "values (:u, :p, :d, :r, :pts, :lvl, :n, :sb, :sn, :co2, :kwh, cast(:b as jsonb), :pt) "
           "on conflict (user_id, property_id) do update set district = excluded.district, region = excluded.region, "
           "property_type = excluded.property_type, "
           "points = excluded.points, level = excluded.level, retrofits_applied = excluded.retrofits_applied, "
           "score_baseline = excluded.score_baseline, score_now = excluded.score_now, "
           "carbon_saved_kg = excluded.carbon_saved_kg, kwh_saved = excluded.kwh_saved, badges = excluded.badges, "
           "updated_at = now()",
           u=row["user_id"], p=row["property_id"], d=row.get("district"), r=row.get("region"), pts=row["points"],
           lvl=row["level"], n=row["retrofits_applied"], sb=row.get("score_baseline"), sn=row.get("score_now"),
           co2=row.get("carbon_saved_kg"), kwh=row.get("kwh_saved"), b=jd(row.get("badges", [])),
           pt=row.get("property_type"))


def delete_game_score(user_id: str, property_id: str) -> None:
    if not DB.ensure("home"):
        with _LOCAL_LOCK:
            data = _local_load()
            data["game"].pop(f"{user_id}|{property_id}", None)
            _local_save(data)
        return
    DB.run("delete from home.game_scores where user_id = :u and property_id = :p", u=user_id, p=property_id)


def list_game_scores(district: Optional[str] = None, region: Optional[str] = None, limit: int = 100) -> List[Dict]:
    """Leaderboard rows (all users), optionally filtered to a postcode district or a region."""
    keys = ["user_id", "property_id", "district", "region", "points", "level", "retrofits_applied",
            "score_baseline", "score_now", "carbon_saved_kg", "badges", "property_type"]
    if not DB.ensure("home"):
        rows = [r for r in _local_load()["game"].values()
                if (not district or r.get("district") == district) and (not region or r.get("region") == region)]
        return sorted(rows, key=lambda r: -r["points"])[:limit]
    where, params = [], {}
    if district:
        where.append("district = :d")
        params["d"] = district
    if region:
        where.append("region = :r")
        params["r"] = region
    sql = (f"select {', '.join(keys)} from home.game_scores " + (f"where {' and '.join(where)} " if where else "")
           + f"order by points desc, updated_at limit {int(limit)}")
    return [dict(zip(keys, r)) for r in DB.run(sql, **params)]


# ----------------------------------------------------------------------------------------------
# llm group
# ----------------------------------------------------------------------------------------------
def log_explanation(kind: str, expl: Dict, report_id: Optional[str], user_id: Optional[str]) -> None:
    if not DB.ensure("llm"):
        return
    g = expl.get("grounding") or {}
    DB.run(
        """insert into llm.explanations (report_id, user_id, kind, provider, model, generator, grounded_pct, numbers_found,
             unsupported, attempts, latency_ms, question)
           values (:r, :u, :k, :p, :m, :gen, :gp, :nf, cast(:us as jsonb), cast(:at as jsonb), :lat, :q)""",
        r=report_id, u=user_id, k=kind, p=expl.get("provider"), m=expl.get("model"), gen=expl.get("generator", "template"),
        gp=g.get("grounded_pct"), nf=g.get("numbers_found"), us=jd(g.get("unsupported", [])), at=jd(expl.get("attempts", [])),
        lat=expl.get("latency_ms"), q=expl.get("question"))


# ----------------------------------------------------------------------------------------------
# Read-only, user-scoped table access (used by the chatbot's MCP-style Neon tools)
# ----------------------------------------------------------------------------------------------
# table -> (column that holds the owner's id, or None for tables without user data; columns shown)
# Large or internal columns (full report JSON, attempts) are never exposed.
USER_TABLES: Dict[str, tuple] = {
    "app.users": ("user_id", "user_id, email, first_seen, last_seen, n_requests"),
    "app.saved_properties": ("user_id", "property_id, label, created_at, updated_at"),
    "engine.reports": ("user_id", "created_at, property_id, is_whatif, question, score, classification, score_after, "
                                  "improvement_potential_pct, elec_saving_kwh, gas_saving_kwh, carbon_t_co2e, "
                                  "value_low_gbp, value_high_gbp, generator"),
    "mem.customer_memory": ("customer_id", "rejected_retrofits, constraints, completed_retrofits, notes, updated_at"),
    "mem.events": ("customer_id", "created_at, kind, payload"),
    "llm.explanations": ("user_id", "created_at, kind, model, generator, grounded_pct, numbers_found, latency_ms, question"),
    "home.applied_retrofits": ("user_id", "property_id, retrofit_id, applied_on, cost_gbp, notes, created_at"),
    "home.game_scores": ("user_id", "property_id, district, region, points, level, retrofits_applied, score_baseline, "
                                    "score_now, carbon_saved_kg, badges, updated_at"),
    "ops.table_groups": (None, "group_name, tables, created_at"),
}


def query_user_table(table: str, user_id: str, limit: int = 20) -> Dict:
    """Rows of one whitelisted table, filtered to `user_id` (never another user's rows). Read-only.
    Returns {"table", "columns", "rows", "note"}; a table whose group was never created is reported, not created."""
    if table not in USER_TABLES:
        return {"table": table, "columns": [], "rows": [], "note": f"Unknown table. Allowed: {', '.join(USER_TABLES)}"}
    owner_col, cols = USER_TABLES[table]
    limit = max(1, min(int(limit or 20), 50))
    if not DB.enabled or DB.cooling_down:
        if table == "engine.reports":
            rows = list_reports(user_id, limit)
            keys = [c.strip() for c in cols.split(",")]
            return {"table": table, "columns": keys, "rows": [[r.get(k) for k in keys] for r in rows], "note": "local fallback store"}
        if table == "app.saved_properties":
            rows = list_saved_properties(user_id)[:limit]
            return {"table": table, "columns": ["property_id", "label"],
                    "rows": [[p["property_id"], p.get("display_name")] for p in rows], "note": "local fallback store"}
        return {"table": table, "columns": [], "rows": [], "note": "Neon is not connected, so this table is unavailable."}
    if not DB.run("select to_regclass(:t) is not null", t=table)[0][0]:
        return {"table": table, "columns": [], "rows": [], "note": "This table group has not been created yet (nothing has needed it)."}
    order = "created_at desc" if "created_at" in cols else "1"
    where = f"where {owner_col} = :me " if owner_col else ""
    params = {"me": user_id} if owner_col else {}
    rows = DB.run(f"select {cols} from {table} {where}order by {order} limit {limit}", **params)  # names are whitelisted
    columns = [c.strip() for c in cols.split(",")]
    out_rows = [[v.isoformat(timespec="seconds") if isinstance(v, datetime) else v for v in r] for r in rows]
    return {"table": table, "columns": columns, "rows": out_rows, "note": None}


def llm_stats() -> Dict:
    if not DB.ensure("llm"):
        return {}
    rows = DB.run("""select kind, generator, count(*), avg(grounded_pct), avg(latency_ms),
                            sum(case when jsonb_array_length(coalesce(unsupported, '[]'::jsonb)) > 0 then 1 else 0 end)
                     from llm.explanations group by kind, generator order by kind, generator""")
    return {"by_kind_generator": [{"kind": k, "generator": g, "n": int(n), "avg_grounded_pct": float(gp) if gp is not None else None,
                                   "avg_latency_ms": float(lat) if lat is not None else None, "with_unsupported": int(u or 0)}
                                  for k, g, n, gp, lat, u in rows]}


# ----------------------------------------------------------------------------------------------
# status
# ----------------------------------------------------------------------------------------------
def status() -> Dict:
    if not DB.enabled:
        return {"enabled": False, "reason": "DATABASE_URL not set: memory and history use local JSON files"}
    if DB.cooling_down:
        return {"enabled": True, "connected": False, "error": DB.last_error,
                "fallback": "local JSON until the retry window passes"}
    try:
        DB.ensure("ops")
        version = DB.run("select current_setting('server_version'), current_database()")[0]
        groups = DB.run("select group_name, tables, created_at from ops.table_groups order by created_at")
        return {"enabled": True, "connected": True, "transport": DB.transport,
                "server_version": version[0], "database": version[1],
                "host": urlsplit(DB.url).hostname,
                "table_groups": [{"group": g, "tables": t, "created_at": c.isoformat()} for g, t, c in groups],
                "groups_not_yet_created": [g for g in GROUPS if g not in {r[0] for r in groups}]}
    except Exception as e:
        return {"enabled": True, "connected": False, "error": f"{type(e).__name__}: {e}"}


def remove_duplicate_reports() -> int:
    """One-off cleanup: delete repeated report rows, keeping the newest of each identical record."""
    if not DB.ensure("engine"):
        return 0
    removed = 0
    for (uid,) in DB.run("select distinct user_id from engine.reports where user_id is not null"):
        rows = list_reports(uid, 100000, dedupe=False)
        keep = {r["report_id"] for r in _dedupe(rows)}
        for r in rows:
            if r["report_id"] not in keep:
                DB.run("delete from engine.reports where report_id = :id", id=r["report_id"])
                removed += 1
    return removed

