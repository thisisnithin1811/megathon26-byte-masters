"""Customer memory (optional extension).

Stored in Neon (`mem.customer_memory` + an append-only `mem.events` log, created the first time memory is
used) when DATABASE_URL is set; otherwise in a local JSON file. Memory can only REMOVE or re-rank options
(rejected retrofits, constraints, completed work); it never changes scores or estimates, which always
come from the engines. The event log lets the dashboard show how recommendations change as memory builds up.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List

from ..db import DB, jd

_DEFAULT_DIR = Path("/tmp") if os.getenv("VERCEL") else Path(__file__).resolve().parent.parent / "data"  # Vercel: only /tmp is writable
STORE = Path(os.getenv("MEMORY_PATH") or _DEFAULT_DIR / "memory.json")
_CACHE: Dict[str, Dict] = {}
_LOCK = threading.Lock()


def _empty() -> Dict:
    return {"rejected_retrofits": [], "notes": [], "constraints": None, "completed_retrofits": [], "events": []}


def _load_file() -> Dict:
    return json.loads(STORE.read_text(encoding="utf-8")) if STORE.exists() else {}


def _db_get(customer_id: str) -> Dict:
    rows = DB.run("select rejected_retrofits, constraints, completed_retrofits, notes from mem.customer_memory "
                  "where customer_id = :c", c=customer_id)
    cur = _empty()
    if rows:
        rej, cons, comp, notes = rows[0]
        cur.update(rejected_retrofits=rej or [], constraints=cons, completed_retrofits=comp or [], notes=notes or [])
    ev = DB.run("select kind, payload, created_at from mem.events where customer_id = :c order by created_at", c=customer_id)
    cur["events"] = [{"kind": k, "payload": p, "at": t.isoformat()} for k, p, t in ev]
    return cur


def get(customer_id: str | None) -> Dict:
    if not customer_id:
        return _empty()
    with _LOCK:
        if customer_id in _CACHE:
            return _CACHE[customer_id]
    if DB.ensure("mem"):
        try:
            cur = _db_get(customer_id)
        except Exception:
            cur = _load_file().get(customer_id, _empty())
    else:
        cur = {**_empty(), **_load_file().get(customer_id, {})}
    with _LOCK:
        _CACHE[customer_id] = cur
    return cur


def _events_for(upd: Dict) -> List[Dict]:
    ev = []
    for r in upd.get("rejected_retrofits") or []:
        ev.append({"kind": "rejected_retrofit", "payload": {"retrofit": r}})
    for r in upd.get("restored_retrofits") or []:
        ev.append({"kind": "restored_retrofit", "payload": {"retrofit": r}})
    for c in upd.get("completed_retrofits") or []:
        ev.append({"kind": "completed_retrofit", "payload": c})
    if upd.get("constraints"):
        ev.append({"kind": "constraints", "payload": upd["constraints"]})
    if upd.get("note"):
        ev.append({"kind": "note", "payload": {"text": upd["note"]}})
    return ev


def update(customer_id: str, upd: Dict) -> Dict:
    cur = {k: (list(v) if isinstance(v, list) else v) for k, v in get(customer_id).items()}
    restored = set(upd.get("restored_retrofits") or [])
    cur["rejected_retrofits"] = sorted((set(cur["rejected_retrofits"]) | set(upd.get("rejected_retrofits") or [])) - restored)
    if upd.get("constraints"):
        cur["constraints"] = {**(cur.get("constraints") or {}), **upd["constraints"]}
    known = {c.get("retrofit") for c in cur["completed_retrofits"]}
    cur["completed_retrofits"] = cur["completed_retrofits"] + [c for c in (upd.get("completed_retrofits") or [])
                                                               if c.get("retrofit") not in known]
    if upd.get("note"):
        cur["notes"] = cur["notes"] + [upd["note"]]
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    new_events = [{**e, "at": now} for e in _events_for(upd)]
    cur["events"] = cur.get("events", []) + new_events

    if DB.ensure("mem"):
        DB.run("""insert into mem.customer_memory (customer_id, rejected_retrofits, constraints, completed_retrofits, notes)
                  values (:c, cast(:r as jsonb), cast(:k as jsonb), cast(:d as jsonb), cast(:n as jsonb))
                  on conflict (customer_id) do update set rejected_retrofits = excluded.rejected_retrofits,
                    constraints = excluded.constraints, completed_retrofits = excluded.completed_retrofits,
                    notes = excluded.notes, updated_at = now()""",
               c=customer_id, r=jd(cur["rejected_retrofits"]), k=jd(cur["constraints"]) if cur["constraints"] else None,
               d=jd(cur["completed_retrofits"]), n=jd(cur["notes"]))
        for e in new_events:
            DB.run("insert into mem.events (customer_id, kind, payload) values (:c, :k, cast(:p as jsonb))",
                   c=customer_id, k=e["kind"], p=jd(e["payload"]))
    else:
        data = _load_file()
        data[customer_id] = cur
        STORE.parent.mkdir(parents=True, exist_ok=True)
        STORE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    with _LOCK:
        _CACHE[customer_id] = cur
    return cur


def reset(customer_id: str) -> Dict:
    if DB.ensure("mem"):
        DB.run("delete from mem.customer_memory where customer_id = :c", c=customer_id)
        DB.run("delete from mem.events where customer_id = :c", c=customer_id)
    else:
        data = _load_file()
        data.pop(customer_id, None)
        if STORE.exists():
            STORE.write_text(json.dumps(data, indent=2), encoding="utf-8")
    with _LOCK:
        _CACHE.pop(customer_id, None)
    return _empty()
