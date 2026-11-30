"use client";

import { useState } from "react";
import { CartesianGrid, ReferenceLine, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis, ZAxis } from "recharts";
import { engine, fmt } from "@/lib/api";
import type { PackageRanking, PickKey, RankedPackage, Report } from "@/lib/types";
import { compactNumber, shortLabel } from "./chart-ticks";

const PICK_ORDER: PickKey[] = ["recommended", "best_value", "max_energy", "max_carbon", "max_score"];

function Chips({ names }: { names: string[] }) {
  return (
    <span className="pk-chips">
      {names.map((n) => <span key={n} className="pk-chip">{shortLabel(n)}</span>)}
    </span>
  );
}

function money(p: RankedPackage) {
  return p.cost.grant_gbp ? `${fmt.gbp(p.cost.mid)} after ${fmt.gbp(p.cost.grant_gbp)} grant` : fmt.gbp(p.cost.mid);
}

// Budget-aware ranking of whole upgrade packages: every combination of the feasible upgrades, simulated with
// interactions, costed, and ranked on several objectives by the engine. No AI involved.
export function PackagesCard({ base, onTry, canSave, onSaved, busy }: {
  base: Report;
  onTry?: (retrofits: string[]) => void;
  canSave?: boolean;
  onSaved?: () => void;
  busy?: boolean;
}) {
  const pid = base.meta.property_id;
  const [data, setData] = useState<PackageRanking | null>(base.packages ?? null);
  const [budget, setBudget] = useState<string>(base.packages?.budget_gbp != null ? String(base.packages.budget_gbp) : "");
  const [loading, setLoading] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);

  async function rank(value: string) {
    setLoading(true);
    setErr(null);
    setSaved(false);
    try {
      const q = value.trim() ? `?budget_gbp=${encodeURIComponent(Number(value))}` : "";
      setData(await engine<PackageRanking>(`properties/${encodeURIComponent(pid)}/packages${q}`));
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  async function save() {
    setLoading(true);
    setErr(null);
    try {
      await engine("me/memory", { method: "POST", body: { constraints: { budget_gbp: budget.trim() ? Number(budget) : null } } });
      setSaved(true);
      onSaved?.();
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setLoading(false);
    }
  }

  if (!data) return null;
  const byId = Object.fromEntries(data.packages.map((p) => [p.id, p]));
  // one tile per distinct package; a package can hold several picks
  const tiles: { p: RankedPackage; labels: string[] }[] = [];
  for (const k of PICK_ORDER) {
    const p = byId[data.picks[k] ?? ""];
    if (!p) continue;
    const t = tiles.find((x) => x.p.id === p.id);
    if (t) t.labels.push(data.pick_labels[k]);
    else tiles.push({ p, labels: [data.pick_labels[k]] });
  }
  const inBudget = data.frontier.filter((f) => f.within_budget && !f.pareto);
  const front = data.frontier.filter((f) => f.pareto);
  const out = data.frontier.filter((f) => !f.within_budget);
  const badBudget = budget.trim() !== "" && (!Number.isFinite(Number(budget)) || Number(budget) < 0);

  return (
    <section className="card" aria-labelledby="qpk">
      <div className="card-h">
        <div>
          <span className="eyebrow" id="qpk">Budget-aware plan</span>
          <h2 style={{ fontSize: "1.25rem", marginTop: ".2rem" }}>Best upgrade packages</h2>
        </div>
        <span className="badge">{data.evaluated} combinations compared</span>
      </div>

      <form className="pk-budget" onSubmit={(e) => { e.preventDefault(); if (!badBudget) rank(budget); }}>
        <label className="field">
          <span>Budget</span>
          <span className="pk-input">
            <i>£</i>
            <input className="input" inputMode="numeric" type="number" min={0} step={100} placeholder="No limit"
              value={budget} onChange={(e) => setBudget(e.target.value)} aria-invalid={badBudget} />
          </span>
        </label>
        <button className="btn sm" disabled={loading || busy || badBudget}>{loading ? "Ranking…" : "Rank packages"}</button>
        {budget && <button type="button" className="btn ghost sm" disabled={loading} onClick={() => { setBudget(""); rank(""); }}>No limit</button>}
        {canSave && <button type="button" className="btn ghost sm" disabled={loading || badBudget} onClick={save}>{saved ? "Saved" : "Save as my budget"}</button>}
        <span className="small pk-count">
          {data.budget_gbp != null ? `${data.within_budget} fit ${fmt.gbp(data.budget_gbp)}` : "No budget limit"}
          {data.budget_source === "your saved budget" ? " (your saved budget)" : ""}
        </span>
      </form>
      {err && <p className="alert err">{err}</p>}
      {data.note && <p className="alert">{data.note}</p>}

      {tiles.length > 0 && (
        <div className="pk-picks">
          {tiles.map(({ p, labels }) => (
            <article key={p.id} className={`pk-pick ${labels.includes(data.pick_labels.recommended) ? "lead" : ""}`}>
              <div className="pk-labels">{labels.map((l) => <span key={l} className="badge ok">{l}</span>)}</div>
              <Chips names={p.names} />
              <dl className="pk-figs">
                <div><dt>Cost</dt><dd>{money(p)}</dd></div>
                <div><dt>Bills</dt><dd className={p.bill_saving_gbp_yr.total < 0 ? "up" : ""}>
                  {p.bill_saving_gbp_yr.total < 0 ? `+${fmt.gbp(-p.bill_saving_gbp_yr.total)}` : `−${fmt.gbp(p.bill_saving_gbp_yr.total)}`} a year</dd></div>
                <div><dt>Payback</dt><dd>{p.payback_years != null ? `${fmt.num(p.payback_years, 1)} yrs` : "n/a"}</dd></div>
                <div><dt>Energy</dt><dd>{fmt.kwh(p.savings.total_kwh)} less</dd></div>
                <div><dt>CO₂e</dt><dd>{fmt.num(p.co2e_t_yr, 2)} t less</dd></div>
                <div><dt>Score</dt><dd>{base.green_home_score.score} &gt; {p.score_after}</dd></div>
              </dl>
              {onTry && <button className="btn ghost sm block" disabled={busy} onClick={() => onTry(p.retrofits)}>Try this package</button>}
            </article>
          ))}
        </div>
      )}

      {data.frontier.length > 1 && (
        <figure className="pk-chart">
          <figcaption className="small">Every combination: cost against yearly bill saving. Green points are the best trade-offs.</figcaption>
          <div style={{ height: 240 }}>
            <ResponsiveContainer width="100%" height="100%">
              <ScatterChart margin={{ top: 10, right: 12, bottom: 4, left: 0 }}>
                <CartesianGrid strokeDasharray="2 4" stroke="var(--line)" />
                <XAxis type="number" dataKey="cost" name="Net cost" tickFormatter={(v) => `£${compactNumber(v)}`} tick={{ fontSize: 11, fill: "var(--muted)" }} />
                <YAxis type="number" dataKey="bill" name="Bill saving" width={52} tickFormatter={(v) => `£${compactNumber(v)}`} tick={{ fontSize: 11, fill: "var(--muted)" }} />
                <ZAxis range={[46, 46]} />
                <Tooltip cursor={{ strokeDasharray: "3 3" }}
                  contentStyle={{ background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 10, fontSize: 12 }}
                  formatter={(v, n) => [fmt.gbp(Number(v)) + (n === "Bill saving" ? " a year" : ""), n]}
                  labelFormatter={() => ""} />
                {data.budget_gbp != null && <ReferenceLine x={data.budget_gbp} stroke="var(--clay)" strokeDasharray="4 3" label={{ value: "Budget", fontSize: 11, fill: "var(--clay)", position: "insideTopRight" }} />}
                <ReferenceLine y={0} stroke="var(--muted)" />
                <Scatter name="Over budget" data={out} fill="var(--line)" />
                <Scatter name="Within budget" data={inBudget} fill="var(--muted)" />
                <Scatter name="Best trade-offs" data={front} fill="var(--spruce)" />
              </ScatterChart>
            </ResponsiveContainer>
          </div>
        </figure>
      )}

      {data.packages.length > 0 && (
        <div className="table-wrap" style={{ boxShadow: "none" }}>
          <table className="table compact pk-table">
            <thead>
              <tr>
                <th className="num">#</th><th>Package</th><th className="num">Net cost</th><th className="num">Bills / yr</th>
                <th className="num">Payback</th><th className="num">Electricity</th><th className="num">Gas</th>
                <th className="num">CO₂e</th><th className="num">Score</th>
              </tr>
            </thead>
            <tbody>
              {data.packages.slice(0, 10).map((p) => (
                <tr key={p.id} className={p.id === data.picks.recommended ? "pk-row-lead" : ""}>
                  <td className="num muted">{p.rank}</td>
                  <td>
                    <Chips names={p.names} />
                    {p.pareto && <span className="small pk-flag">best trade-off</span>}
                  </td>
                  <td className="num nowrap" title={`${fmt.gbp(p.cost.low)}–${fmt.gbp(p.cost.high)}${p.cost.grant_gbp ? `, after a ${fmt.gbp(p.cost.grant_gbp)} grant` : ""}`}>{fmt.gbp(p.cost.mid)}</td>
                  <td className={`num nowrap ${p.bill_saving_gbp_yr.total < 0 ? "up" : ""}`}>{fmt.gbp(p.bill_saving_gbp_yr.total)}</td>
                  <td className="num nowrap">{p.payback_years != null ? `${fmt.num(p.payback_years, 1)} y` : "n/a"}</td>
                  <td className={`num nowrap ${p.savings.electricity_kwh != null && p.savings.electricity_kwh < 0 ? "up" : ""}`}>{fmt.num(p.savings.electricity_kwh)}</td>
                  <td className="num nowrap">{fmt.num(p.savings.gas_kwh)}</td>
                  <td className="num nowrap">{fmt.num(p.co2e_t_yr, 2)} t</td>
                  <td className="num nowrap">{p.score_after}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="caveat" style={{ marginTop: ".6rem" }} title={data.prices.source}>
        kWh saved a year (negative means use rises). Bills at {fmt.num(data.prices.electricity_gbp_per_kwh * 100, 2)}p electricity
        and {fmt.num(data.prices.gas_gbp_per_kwh * 100, 2)}p gas per kWh. Costs are indicative{data.include_grants ? ", net of eligible grants" : ""}.
      </p>
    </section>
  );
}
