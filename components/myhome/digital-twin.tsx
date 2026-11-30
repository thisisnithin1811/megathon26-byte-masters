"use client";

import dynamic from "next/dynamic";
import { useEffect, useMemo, useState } from "react";
import { engine, fmt } from "@/lib/api";
import type { HomeFeatures } from "@/lib/types";
import type { TwinView } from "./twin-3d";

const Twin3D = dynamic(() => import("./twin-3d"), {
  ssr: false,
  loading: () => <div className="skeleton" style={{ height: "100%", minHeight: 440 }} />,
});

type State = {
  score: number; classification: string; epc_band: string | null;
  electricity_kwh: number | null; gas_kwh: number | null; emissions_kg_yr: number | null;
  value_low: number | null; value_high: number | null; uplift_pct: { low: number; high: number } | null; baseline_value: number | null;
};
type Option = { retrofit_id: string; name: string; suitability: string; install_order: number; group: string; applied: boolean; selected: boolean };
export type SimResult = {
  applied: string[]; proposed: string[]; plan_order: string[]; rejected: { retrofit_id: string; reason: string }[];
  options: Option[]; current: State; proposed_state: State;
  change: { score: number | null; electricity_kwh: number | null; gas_kwh: number | null; emissions_kg_yr: number | null };
  steps: { retrofit: string; space_heating_reduction_frac?: number }[]; interaction_adjustment_kwh: number | null;
  value_caveat: string; engine: { ms: number; llm_used: boolean; note: string };
  model: { now: HomeFeatures; proposed: HomeFeatures; proposed_ids: string[]; applied_ids: string[] };
};

const GROUPS = ["Insulation", "Controls", "Heating", "Renewables"];
const SHORT: Record<string, string> = {
  loft_insulation: "Loft insulation", cavity_wall_insulation: "Cavity wall insulation", solid_wall_insulation: "Solid wall insulation",
  double_glazing: "Double glazing", smart_thermostat: "Smart controls", heat_pump: "Heat pump", solar_pv: "Solar panels",
};
const keyOf = (ids: string[]) => [...ids].sort().join(",");

function Change({ label, value, unit, goodWhenPositive = true, note }: { label: string; value: number | null; unit: string; goodWhenPositive?: boolean; note?: string }) {
  if (value == null) return <div className="twin-metric"><span>{label}</span><strong>n/a</strong></div>;
  const zero = Math.round(value) === 0;
  const good = goodWhenPositive ? value > 0 : value < 0;
  return (
    <div className={`twin-metric ${zero ? "" : good ? "good" : "bad"}`}>
      <span>{label}</span>
      <strong>{zero ? "No change" : `${value > 0 ? "−" : "+"}${Math.abs(Math.round(value)).toLocaleString("en-GB")} ${unit}`}</strong>
      {note && <small>{note}</small>}
    </div>
  );
}

export function DigitalTwin({ propertyId, revision }: { propertyId: string; revision: string }) {
  const [selected, setSelected] = useState<string[]>([]);
  const [results, setResults] = useState<Record<string, SimResult>>({});
  const [errors, setErrors] = useState<Record<string, string>>({});
  const [view, setView] = useState<TwinView>("split");
  const [pinned, setPinned] = useState<{ name: string; r: SimResult }[]>([]);
  const cacheKey = `${propertyId}|${revision}|${keyOf(selected)}`;
  const result = results[cacheKey];
  const shown = result ?? Object.entries(results).filter(([k]) => k.startsWith(`${propertyId}|${revision}|`)).map(([, v]) => v).pop();

  useEffect(() => {
    if (results[cacheKey] || errors[cacheKey]) return;
    let live = true;
    engine<SimResult>(`me/homes/${encodeURIComponent(propertyId)}/simulate`, { method: "POST", body: { retrofits: selected } })
      .then((r) => live && setResults((m) => ({ ...m, [cacheKey]: r })))
      .catch((e: Error) => live && setErrors((m) => ({ ...m, [cacheKey]: e.message })));
    return () => {
      live = false;
    };
  }, [cacheKey, propertyId, selected, results, errors]);

  const options = useMemo(() => shown?.options ?? [], [shown]);
  const byGroup = useMemo(() => GROUPS.map((g) => ({ g, items: options.filter((o) => o.group === g) })).filter((x) => x.items.length), [options]);
  const toggle = (id: string) => setSelected((s) => (s.includes(id) ? s.filter((x) => x !== id) : [...s, id]));
  const preset = (groups: string[]) =>
    setSelected(options.filter((o) => !o.applied && groups.includes(o.group)).map((o) => o.retrofit_id));

  const marks = (ids: string[], mark: "done" | "proposed") => Object.fromEntries(ids.map((i) => [i, mark]));
  const cur = shown?.current, pro = shown?.proposed_state;
  const pending = !result;

  return (
    <section className="card twin">
      <div className="card-h">
        <div>
          <span className="eyebrow">Digital twin</span>
          <h2 style={{ fontSize: "1.3rem", marginTop: ".2rem" }}>Your home today vs. with the upgrades you choose</h2>
        </div>
        <div className="tabs" role="group" aria-label="View">
          {(["split", "today", "upgraded"] as TwinView[]).map((v) => (
            <button key={v} className="tab" aria-pressed={view === v} onClick={() => setView(v)}>
              {v === "split" ? "Side by side" : v === "today" ? "Today" : "Upgraded"}
            </button>
          ))}
        </div>
      </div>

      <div className="twin-grid">
        <div className="twin-canvas">
          {shown && cur && pro ? (
            <Twin3D view={view}
              today={{ features: shown.model.now, marks: marks(shown.applied, "done"),
                       title: { text: `Today ${cur.score}/100`, sub: cur.classification, tone: "today" } }}
              upgraded={{ features: shown.model.proposed,
                          marks: { ...marks(shown.applied, "done"), ...marks(shown.proposed, "proposed") },
                          title: { text: `Upgraded ${pro.score}/100`, sub: pro.classification, tone: "upgraded" } }} />
          ) : (
            <div className="skeleton" style={{ height: "100%", minHeight: 440 }} />
          )}
          <div className="twin-legend">
            <span><i className="dot done" /> Already Done</span>
            <span><i className="dot proposed" /> Proposed</span>
            <span className="small twin-hint">
              <span className="hint-pointer">Drag to Rotate, Scroll to Zoom</span>
              <span className="hint-touch">Drag to Rotate, Pinch to Zoom</span>
            </span>
          </div>
        </div>

        <div className="twin-side">
          <div className="twin-presets">
            <button className="btn ghost sm" onClick={() => preset(["Insulation"])}>Insulation First</button>
            <button className="btn ghost sm" onClick={() => preset(["Insulation", "Heating"])}>Heat pump</button>
            <button className="btn ghost sm" onClick={() => preset(GROUPS)}>Everything</button>
            {selected.length > 0 && <button className="linkbtn" onClick={() => setSelected([])}>Clear</button>}
          </div>
          {byGroup.map(({ g, items }) => (
            <div key={g} className="twin-group">
              <div className="twin-group-h"><span className="step-num">{GROUPS.indexOf(g) + 1}</span>{g}</div>
              {items.map((o) => (
                <label key={o.retrofit_id} className={`twin-toggle ${o.applied ? "done" : ""}`}>
                  <input type="checkbox" disabled={o.applied} checked={o.applied || selected.includes(o.retrofit_id)}
                    onChange={() => toggle(o.retrofit_id)} />
                  <span className="switch" aria-hidden="true" />
                  <span className="twin-toggle-name">{SHORT[o.retrofit_id] ?? o.name}</span>
                  {o.applied ? <span className="badge ok">done</span> : <span className={`suit suit-${o.suitability}`}>{o.suitability}</span>}
                </label>
              ))}
            </div>
          ))}
          {shown && shown.plan_order.length > 0 && (
            <p className="small" style={{ margin: ".25rem 0 0" }}>
              Applied in this order: {shown.plan_order.map((r) => SHORT[r] ?? r).join(", then ")}
            </p>
          )}
        </div>
      </div>

      {errors[cacheKey] && <p className="alert err">{errors[cacheKey]}</p>}

      {cur && pro && shown && (
        <>
          <div className={`twin-results ${pending ? "pending" : ""}`}>
            <div className="twin-score">
              <span>Green Home Score</span>
              <strong>{cur.score}<em>&gt;</em>{pro.score}</strong>
              <div>
                <span className="pill" data-c={cur.classification}>{cur.classification}</span>
                {pro.classification !== cur.classification && <> &gt; <span className="pill" data-c={pro.classification}>{pro.classification}</span></>}
              </div>
            </div>
            <Change label="Electricity" value={shown.change.electricity_kwh} unit="kWh/yr"
              note={(shown.change.electricity_kwh ?? 0) < 0 ? "rises: the heat pump runs on electricity" : undefined} />
            <Change label="Gas" value={shown.change.gas_kwh} unit="kWh/yr" />
            <Change label="Emissions" value={shown.change.emissions_kg_yr} unit="kg CO₂e/yr" />
            <div className="twin-metric">
              <span>Indicative value</span>
              <strong>{pro.uplift_pct && shown.proposed.length ? `${fmt.gbp(pro.value_low)}–${fmt.gbp(pro.value_high)}` : fmt.gbp(cur.value_low)}</strong>
              <small>{pro.uplift_pct && shown.proposed.length ? `+${pro.uplift_pct.low}–${pro.uplift_pct.high}% vs ${fmt.gbp(pro.baseline_value)}` : "pick upgrades to see the range"}</small>
            </div>
          </div>
          <div className="twin-foot">
            <span className="badge ok">{pending ? "Recalculating…" : `Recalculated by the engines in ${shown.engine.ms} ms`}</span>
            <span className="badge">No AI involved in these numbers</span>
            {shown.interaction_adjustment_kwh != null && shown.proposed.length > 1 && (
              <span className="badge">Interaction adjustment {fmt.kwh(shown.interaction_adjustment_kwh)}</span>
            )}
            {shown.proposed.length > 0 && pinned.length < 3 && (
              <button className="btn sm ghost" onClick={() => setPinned((p) => [...p, { name: `Scenario ${String.fromCharCode(65 + p.length)}`, r: shown }])}>
                Pin to compare
              </button>
            )}
          </div>
          {shown.rejected.length > 0 && (
            <p className="alert">{shown.rejected.map((x) => `${SHORT[x.retrofit_id] ?? x.retrofit_id}: ${x.reason}`).join("; ")}</p>
          )}
        </>
      )}

      {pinned.length > 0 && (
        <div className="table-wrap" style={{ boxShadow: "none", marginTop: "1rem" }}>
          <table className="table compact">
            <thead>
              <tr><th>Scenario</th><th>Upgrades</th><th className="num">Score</th><th className="num">Electricity</th><th className="num">Gas</th><th className="num">CO₂e cut</th><th>Value range</th><th /></tr>
            </thead>
            <tbody>
              {pinned.map(({ name, r }, i) => (
                <tr key={i}>
                  <td><b>{name}</b></td>
                  <td className="small">{r.proposed.map((x) => SHORT[x] ?? x).join(", ")}</td>
                  <td className="num">{r.current.score} &gt; <b>{r.proposed_state.score}</b></td>
                  <td className="num">{r.change.electricity_kwh == null ? "–" : `${r.change.electricity_kwh > 0 ? "−" : "+"}${Math.abs(Math.round(r.change.electricity_kwh)).toLocaleString("en-GB")}`}</td>
                  <td className="num">{r.change.gas_kwh == null ? "–" : `${r.change.gas_kwh > 0 ? "−" : "+"}${Math.abs(Math.round(r.change.gas_kwh)).toLocaleString("en-GB")}`}</td>
                  <td className="num">{r.change.emissions_kg_yr == null ? "–" : `${fmt.num(r.change.emissions_kg_yr / 1000, 2)} t`}</td>
                  <td className="small">{fmt.gbp(r.proposed_state.value_low)}–{fmt.gbp(r.proposed_state.value_high)}</td>
                  <td><button className="linkbtn" onClick={() => setPinned((p) => p.filter((_, j) => j !== i))}>Remove</button></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </section>
  );
}
