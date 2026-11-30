"use client";

import { useState } from "react";
import { engine, fmt, useEngine } from "@/lib/api";
import type { Report } from "@/lib/types";

export function ExplanationCard({ r, title }: { r: Report; title: string }) {
  const e = r.explanation;
  const g = e.grounding;
  return (
    <section className="card explain">
      <div className="card-h">
        <h3>{title}</h3>
        <span className={`badge ${e.generator === "llm" ? "ok" : ""}`}>
          {e.generator === "llm" ? "AI explanation" : "Template"}
        </span>
      </div>
      {e.question && <p className="small" style={{ fontStyle: "italic" }}>“{e.question}”</p>}
      <p className="explain-text">{e.text}</p>
      <div className="grounding">
        <span className={`badge ${g.grounded_pct === 100 ? "ok" : "warn"}`}>
          {g.numbers_verified}/{g.numbers_found} numbers verified against the report
        </span>
        {e.latency_ms != null && <span className="badge">{e.latency_ms} ms</span>}
        {e.attempts.length > 1 && <span className="badge warn">retried once</span>}
        {e.generator === "template" && e.attempts.length > 0 && (
          <span className="badge warn" title={JSON.stringify(e.attempts)}>LLM answer rejected or unavailable</span>
        )}
      </div>
    </section>
  );
}

const ALL = [
  ["loft_insulation", "Loft insulation"],
  ["cavity_wall_insulation", "Cavity wall insulation"],
  ["solid_wall_insulation", "Solid wall insulation"],
  ["double_glazing", "Double glazing"],
  ["smart_thermostat", "Smart heating controls"],
  ["heat_pump", "Air source heat pump"],
  ["solar_pv", "Solar panels"],
] as const;

export function WhatIfPanel({
  base,
  onResult,
  busy,
  setBusy,
}: {
  base: Report;
  onResult: (r: Report | null) => void;
  busy: boolean;
  setBusy: (b: boolean) => void;
}) {
  const feasible = new Set(base.recommendations.map((x) => x.retrofit_id));
  const pid = base.meta.property_id;
  // the parent re-mounts this panel (key = report id) whenever the base report changes, so state resets
  const [picked, setPicked] = useState<string[]>(base.package.retrofits);
  const [question, setQuestion] = useState("");
  const [err, setErr] = useState<string | null>(null);
  const suggestions = useEngine<{ questions: string[] }>(`whatif/suggestions/${encodeURIComponent(pid)}`).data?.questions ?? [];

  async function run(body: Record<string, unknown>) {
    setBusy(true);
    setErr(null);
    try {
      const r = await engine<Report>("whatif", { method: "POST", body: { property_id: pid, ...body } });
      onResult(r);
      if (r.scenario?.scenario) setPicked(r.scenario.scenario);
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="card">
      <div className="card-h">
        <h3>Ask a what-if</h3>
        <span className="badge clay">re-runs every model</span>
      </div>
      <form
        onSubmit={(ev) => {
          ev.preventDefault();
          if (question.trim()) run({ question: question.trim() });
        }}
      >
        <label className="field">
          <span>Your question</span>
          <textarea
            className="textarea"
            value={question}
            placeholder="What if I only add solar panels?"
            onChange={(ev) => { setQuestion(ev.target.value); setErr(null); }}
          />
        </label>
        {suggestions.length > 0 && (
          <div className="suggest">
            {suggestions.map((s) => (
              <button type="button" key={s} onClick={() => { setQuestion(s); run({ question: s }); }} disabled={busy}>
                {s}
              </button>
            ))}
          </div>
        )}
        <button className="btn block" disabled={busy || !question.trim()}>
          {busy ? "Recalculating…" : "Ask"}
        </button>
      </form>
      <hr style={{ border: 0, borderTop: "1px solid var(--line)", margin: "1rem 0" }} />
      <fieldset className="checks">
        <legend className="small" style={{ marginBottom: ".4rem" }}>Or build the scenario yourself</legend>
        {ALL.map(([id, label]) => (
          <label key={id} style={{ opacity: feasible.has(id) ? 1 : 0.5 }}>
            <input
              type="checkbox"
              checked={picked.includes(id)}
              onChange={(ev) => setPicked(ev.target.checked ? [...picked, id] : picked.filter((x) => x !== id))}
            />
            <span>
              {label}
              {!feasible.has(id) && <span className="small"> (not feasible here)</span>}
            </span>
          </label>
        ))}
      </fieldset>
      <div style={{ display: "flex", gap: ".5rem" }}>
        <button className="btn ghost block" disabled={busy} onClick={() => run({ retrofits: picked })}>
          Recalculate scenario
        </button>
        <button className="btn ghost sm" disabled={busy} onClick={() => { onResult(null); setPicked(base.package.retrofits); }}>
          Reset
        </button>
      </div>
      {err && <p className="alert err" style={{ marginTop: ".75rem" }}>{err}</p>}
    </section>
  );
}

export function ScenarioDelta({ base, wi }: { base: Report; wi: Report }) {
  const rows: [string, number | null, number | null, (v: number | null) => string][] = [
    ["Score after", base.score_after.score, wi.score_after.score, (v) => (v == null ? "–" : String(v))],
    ["Electricity saved", base.package.savings.electricity_kwh, wi.package.savings.electricity_kwh, fmt.kwh],
    ["Gas saved", base.package.savings.gas_kwh, wi.package.savings.gas_kwh, fmt.kwh],
    ["Net saved", base.package.savings.total_kwh, wi.package.savings.total_kwh, fmt.kwh],
    ["CO₂e cut (t/yr)", base.carbon.total_t_co2e_yr, wi.carbon.total_t_co2e_yr, (v) => fmt.num(v, 2)],
    ["Improvement potential", base.improvement_potential.pct, wi.improvement_potential.pct, (v) => fmt.pct(v)],
    ["Value uplift high", base.property_value.uplift_pct?.high ?? null, wi.property_value.uplift_pct?.high ?? null, (v) => fmt.pct(v)],
  ];
  return (
    <section className="card tint">
      <div className="card-h">
        <h3>Scenario vs full plan</h3>
        <span className="badge">{wi.scenario?.parser === "llm" ? "understood by AI" : wi.scenario?.parser === "keywords" ? "keyword match" : "your selection"}</span>
      </div>
      <p className="small" style={{ margin: 0 }}>
        Scenario: <b>{wi.scenario?.description ?? wi.package.retrofits.join(", ")}</b>
      </p>
      {wi.data_quality.scenario_notes.map((n) => (
        <p key={n} className="alert" style={{ marginTop: ".5rem" }}>{n}</p>
      ))}
      <table className="delta-table">
        <thead>
          <tr><th>Metric</th><th>Full plan</th><th>Scenario</th></tr>
        </thead>
        <tbody>
          {rows.map(([k, a, b, f]) => (
            <tr key={k}><td>{k}</td><td>{f(a)}</td><td><b>{f(b)}</b></td></tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

export function DataNotes({ r }: { r: Report }) {
  const dq = r.data_quality;
  return (
    <section className="card flat">
      <div className="card-h"><h3>Data notes</h3></div>
      <dl style={{ display: "grid", gridTemplateColumns: "max-content minmax(0,1fr)", gap: ".3rem 1rem", margin: 0, fontSize: "var(--step--1)" }}>
        <dt className="muted">Meter months</dt><dd style={{ margin: 0 }}>{dq.months_available} of 12{dq.months_missing.length ? ` (missing ${dq.months_missing.join(", ")})` : ""}</dd>
        <dt className="muted">Annualisation</dt><dd style={{ margin: 0 }}>{dq.annualisation}</dd>
        <dt className="muted">Estimated inputs</dt><dd style={{ margin: 0 }}>{dq.imputed_fields.length ? dq.imputed_fields.join(", ") : "none"}</dd>
        <dt className="muted">Data label</dt><dd style={{ margin: 0 }}>{r.meta.data_label ?? "–"}</dd>
      </dl>
      {dq.warnings.map((w) => (
        <p key={w} className="alert" style={{ marginTop: ".6rem" }}>{w}</p>
      ))}
    </section>
  );
}
