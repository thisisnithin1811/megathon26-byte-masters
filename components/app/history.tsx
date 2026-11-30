"use client";

import Link from "next/link";
import { useState } from "react";
import { engine, fmt, useEngine } from "@/lib/api";
import type { HistoryRow, Memory } from "@/lib/types";

type Event = Memory["events"][number];

const CONSTRAINT_LABEL: Record<string, string> = {
  listed_building: "Listed building",
  conservation_area: "Conservation area",
  outdoor_space_for_heat_pump: "Outdoor space for a heat pump",
  roof_orientation: "Roof orientation",
  budget_gbp: "Budget",
};

const show = (v: unknown) => (v === true ? "yes" : v === false ? "no" : typeof v === "number" ? fmt.gbp(v) : fmt.title(String(v)));
const blank = (v: unknown) => v == null || v === "unknown" || v === "";

// Constraint events carry the full form, so keep only the values that actually changed.
function timeline(events: Event[]): { e: Event; text: string }[] {
  const state: Record<string, unknown> = {};
  const out: { e: Event; text: string }[] = [];
  for (const e of events) {
    const p = e.payload as Record<string, unknown>;
    let text = "";
    switch (e.kind) {
      case "rejected_retrofit": text = `Left out ${fmt.title(String(p.retrofit))}`; break;
      case "restored_retrofit": text = `Considering ${fmt.title(String(p.retrofit))} again`; break;
      case "completed_retrofit": text = `Marked ${fmt.title(String(p.retrofit))} as done${p.completion_date ? ` on ${p.completion_date}` : ""}`; break;
      case "note": text = `Note: ${String(p.text)}`; break;
      case "constraints": {
        const changed = Object.entries(p).filter(([k, v]) => state[k] !== v && !(blank(v) && blank(state[k])));
        for (const [k, v] of Object.entries(p)) state[k] = v;
        text = changed.map(([k, v]) => `${CONSTRAINT_LABEL[k] ?? fmt.title(k)}: ${blank(v) ? "not set" : show(v)}`).join(", ");
        break;
      }
      default: text = fmt.title(e.kind);
    }
    if (text) out.push({ e, text });
  }
  return out.reverse();
}

export function History() {
  const mem = useEngine<Memory>("me/memory");
  const hist = useEngine<HistoryRow[]>("me/history?limit=60");
  const [busy, setBusy] = useState(false);

  async function act(path: string, body?: unknown) {
    setBusy(true);
    try {
      mem.setData(await engine<Memory>(path, { method: "POST", body: body ?? {} }));
    } finally {
      setBusy(false);
    }
  }

  const m = mem.data;
  const items = m ? timeline(m.events) : [];
  const toggles: [string, string, boolean, Record<string, boolean>][] = m ? [
    ["listed_building", "Listed building", Boolean(m.constraints?.listed_building), { listed_building: !m.constraints?.listed_building }],
    ["conservation_area", "Conservation area", Boolean(m.constraints?.conservation_area), { conservation_area: !m.constraints?.conservation_area }],
    ["no_outdoor", "No outdoor space for a heat pump", m.constraints?.outdoor_space_for_heat_pump === false,
      { outdoor_space_for_heat_pump: m.constraints?.outdoor_space_for_heat_pump === false }],
  ] : [];
  return (
    <main id="main">
      <div className="page-head">
        <div>
          <span className="eyebrow">Customer memory</span>
          <h1 className="page-h">History &amp; memory</h1>
          <p className="lead">Your saved reports, and what you have told us about your home.</p>
        </div>
      </div>

      <div className="grid history-grid">
        <section className="card">
          <div className="card-h">
            <h2>What we remember</h2>
            {m && m.events.length > 0 && (
              <button className="linkbtn" disabled={busy} onClick={() => act("me/memory/reset")}>Forget everything</button>
            )}
          </div>
          {mem.error && <p className="alert err">{mem.error}</p>}
          {!m ? (
            <div className="skeleton" style={{ height: 160 }} />
          ) : (
            <div className="mem-grid">
              <div className="mem-state">
                <h3 className="meth-sub" style={{ marginTop: 0 }}>Constraints</h3>
                <div className="toggle-chips">
                  {toggles.map(([k, label, on, body]) => (
                    <button key={k} className="toggle-chip" aria-pressed={on} disabled={busy}
                      onClick={() => act("me/memory", { constraints: body })}>{label}</button>
                  ))}
                </div>
                <h3 className="meth-sub">Left out of your plan</h3>
                {m.rejected_retrofits.length > 0 ? (
                  <div className="toggle-chips">
                    {m.rejected_retrofits.map((r) => (
                      <button key={r} className="toggle-chip" aria-pressed disabled={busy} title="Click to consider it again"
                        onClick={() => act("me/memory", { restored_retrofits: [r] })}>{fmt.title(r)} ✕</button>
                    ))}
                  </div>
                ) : (
                  <p className="small" style={{ margin: 0 }}>Nothing. Press “Not for me” on an upgrade to leave it out.</p>
                )}
                <p className="small mem-note">This changes which upgrades we suggest, never how scores are calculated.</p>
              </div>
              <div className="mem-log">
                <h3 className="meth-sub" style={{ marginTop: 0 }}>Timeline</h3>
                {items.length === 0 ? (
                  <p className="small" style={{ margin: 0 }}>
                    Nothing yet. Use “Not for me” or “I&apos;ve already done this” on <Link className="rowlink" href="/dashboard">a plan</Link>.
                  </p>
                ) : (
                  <ol className="mem-list">
                    {items.map(({ e, text }, i) => (
                      <li key={i} className={e.kind}>
                        <span>{text}</span>
                        <time className="small">
                          {new Date(e.at).toLocaleString("en-GB", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}
                        </time>
                      </li>
                    ))}
                  </ol>
                )}
              </div>
            </div>
          )}
        </section>

        <section className="card">
          <div className="card-h"><h2>Saved reports &amp; what-ifs</h2><span className="small">{hist.data?.length ?? 0} saved</span></div>
          {hist.error && <p className="alert err">{hist.error}</p>}
          {!hist.data ? (
            <div className="skeleton" style={{ height: 240 }} />
          ) : hist.data.length === 0 ? (
            <p className="muted">No reports yet. Open a home on the dashboard and it will appear here.</p>
          ) : (
            <div className="table-wrap" style={{ boxShadow: "none" }}>
              <table className="table history-table">
                <colgroup>
                  <col className="c-when" /><col className="c-home" /><col className="c-what" />
                  <col className="c-num" /><col className="c-num" /><col className="c-num" />
                </colgroup>
                <thead>
                  <tr>
                    <th>When</th><th>Home</th><th>What</th>
                    <th className="num">Score</th><th className="num">Saved / year</th><th className="num">CO₂e cut</th>
                  </tr>
                </thead>
                <tbody>
                  {hist.data.map((h) => {
                    const kwh = (h.elec_saving_kwh ?? 0) + (h.gas_saving_kwh ?? 0);
                    const hasEnergy = h.elec_saving_kwh != null || h.gas_saving_kwh != null;
                    const mine = h.property_id.startsWith("MY-");
                    return (
                      <tr key={h.report_id}>
                        <td className="nowrap">
                          {new Date(h.created_at).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" })}
                          <span className="small">, {new Date(h.created_at).toLocaleTimeString("en-GB", { hour: "2-digit", minute: "2-digit" })}</span>
                        </td>
                        <td className="nowrap">
                          <Link className="rowlink" href={mine ? "/my-home" : `/dashboard?pid=${encodeURIComponent(h.property_id)}`}>
                            {mine ? "MY HOME" : h.property_id}
                          </Link>
                        </td>
                        <td className="history-kind">
                          {h.is_whatif ? <span className="badge clay" title={h.question ?? ""}>What-if</span> : <span className="badge">Report</span>}
                          {h.scenario && <span className="small">{h.scenario.map(fmt.title).join(", ") || "No upgrades"}</span>}
                        </td>
                        <td className="num nowrap"><b>{h.score}</b> &gt; <b>{h.score_after ?? h.score}</b></td>
                        <td className="num nowrap">{hasEnergy ? `${fmt.num(kwh)} kWh` : <span className="muted">n/a</span>}</td>
                        <td className="num nowrap">{h.carbon_t_co2e != null ? `${fmt.num(h.carbon_t_co2e, 2)} t` : <span className="muted">n/a</span>}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </main>
  );
}
