"use client";

import { Bar, BarChart, CartesianGrid, Legend, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { fmt } from "@/lib/api";
import type { Report } from "@/lib/types";
import { compactNumber, WrappedTick } from "./chart-ticks";

function FuelRow({ name, color, before, after, max }: { name: string; color: string; before: number; after: number; max: number }) {
  const d = before - after;
  return (
    <div className="fuel">
      <div className="fuel-name">
        <span className="fuel-dot" style={{ background: color }} />
        {name}
      </div>
      <div className="fuel-bars">
        <div className="fbar before">
          <span className="small">Now</span>
          <div className="fbar-track"><div className="fbar-fill" style={{ width: `${(100 * before) / max}%` }} /></div>
          <span className="v">{fmt.kwh(before)}</span>
        </div>
        <div className="fbar">
          <span className="small">After</span>
          <div className="fbar-track"><div className="fbar-fill" style={{ width: `${(100 * after) / max}%`, background: color }} /></div>
          <span className="v">{fmt.kwh(after)}</span>
        </div>
      </div>
      <div className="fuel-delta">
        {Math.round(d) === 0 ? (
          <span className="muted">No change</span>
        ) : d > 0 ? (
          <span className="down">Saving {fmt.kwh(d)} a year</span>
        ) : (
          <span className="up">Increase of {fmt.kwh(-d)} a year (shown as a negative saving)</span>
        )}
      </div>
    </div>
  );
}

export function EnergyCard({ r }: { r: Report }) {
  const be = r.baseline_energy;
  const a = r.package.after_energy;
  const e0 = be.electricity_kwh_yr, g0 = be.gas_kwh_yr;
  const ok = e0 != null && g0 != null && a.electricity_kwh != null && a.gas_kwh != null;
  const max = ok ? Math.max(e0!, g0!, a.electricity_kwh!, a.gas_kwh!, 1) : 1;
  const chart = r.recommendations.map((x) => ({
    name: x.name, // shortened and wrapped by WrappedTick
    Electricity: Math.round(x.individual_saving.electricity_kwh ?? 0),
    Gas: Math.round(x.individual_saving.gas_kwh ?? 0),
  }));
  return (
    <section className="card" aria-labelledby="q3">
      <div className="card-h">
        <div>
          <span className="eyebrow" id="q3">3. How much energy could I save?</span>
          <h2 style={{ fontSize: "1.25rem", marginTop: ".2rem" }}>Purchased energy, per fuel</h2>
        </div>
        <span className={`badge ${be.source === "metered" ? "ok" : "warn"}`}>
          baseline {be.source}
          {be.intensity_kwh_m2 != null && `, ${fmt.num(be.intensity_kwh_m2)} kWh/m²`}
        </span>
      </div>
      {ok ? (
        <>
          <FuelRow name="Electricity" color="var(--elec)" before={e0!} after={a.electricity_kwh!} max={max} />
          <FuelRow name="Gas" color="var(--gas)" before={g0!} after={a.gas_kwh!} max={max} />
          <div className="map-chips interaction" title="Upgrades are applied one after another, each to the home the previous one left, so their savings overlap.">
            <span className="map-chip"><span>Single upgrades added up</span><b>{fmt.kwh(r.package.sum_of_individual_kwh)}</b></span>
            <span className="map-chip"><span>Overlap</span><b>{fmt.kwh(r.package.interaction_adjustment_kwh)}</b></span>
            <span className="map-chip"><span>Whole plan saves</span><b>{fmt.kwh(r.package.savings.total_kwh)}</b></span>
          </div>
          {chart.length > 0 && (
            <div className="chart-box" style={{ marginTop: "1rem" }}>
              <div style={{ height: 270 }}>
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={chart} margin={{ top: 8, right: 8, left: 0, bottom: 4 }}>
                  <CartesianGrid strokeDasharray="2 4" stroke="var(--line)" vertical={false} />
                  <XAxis dataKey="name" tick={<WrappedTick />} interval={0} height={46} tickLine={false} />
                  <YAxis tick={{ fontSize: 11, fill: "var(--muted)" }} width={48} tickFormatter={compactNumber} />
                  <Tooltip
                    formatter={(v) => fmt.kwh(Number(v))}
                    contentStyle={{ background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 10 }}
                  />
                  <Legend wrapperStyle={{ fontSize: 12 }} />
                  <ReferenceLine y={0} stroke="var(--muted)" />
                  <Bar dataKey="Electricity" fill="var(--elec)" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="Gas" fill="var(--gas)" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
              </div>
              <p className="small chart-caption">Saving per upgrade on its own (kWh/yr). Below zero = use rises.</p>
            </div>
          )}
        </>
      ) : (
        <p className="alert">Not enough meter data or home details to estimate energy use, so savings cannot be estimated.</p>
      )}
    </section>
  );
}

export function CarbonValueCards({ r }: { r: Report }) {
  const c = r.carbon;
  const v = r.property_value;
  const lo = v.value_range_gbp?.low ?? 0, hi = v.value_range_gbp?.high ?? 0, base = v.baseline_gbp ?? 0;
  const min = Math.min(base, lo) * 0.97, max = Math.max(hi, base) * 1.03;
  const x = (val: number) => `${(100 * (val - min)) / (max - min || 1)}%`;
  return (
    <div className="grid grid-2 pair-cards">
      <section className="card impact-card" aria-labelledby="qc">
        <div className="card-h">
          <div>
            <span className="eyebrow" id="qc">Carbon impact</span>
            <h2 className="impact-h">CO₂e change per fuel</h2>
          </div>
        </div>
        {c.available ? (
          <>
            <div className="impact-fig">
              <strong>{fmt.num(c.total_t_co2e_yr, 2)} t</strong>
              <span>CO₂e cut a year with the plan</span>
            </div>
            <table className="delta-table">
              <thead>
                <tr><th>Fuel</th><th>Δ kWh</th><th>kg CO₂e/kWh</th><th>Δ kg CO₂e</th></tr>
              </thead>
              <tbody>
                {c.per_fuel.map((f) => {
                  const ef = c.factors.find((x) => x.fuel === f.fuel);
                  return (
                    <tr key={f.fuel}>
                      <td>{fmt.title(f.fuel)}</td>
                      <td className={(f.delta_kwh ?? 0) < 0 ? "up" : ""}>{fmt.num(f.delta_kwh)}</td>
                      <td>{ef ? ef.kg_co2e_per_kwh.toFixed(3) : "–"}</td>
                      <td className={(f.delta_kg_co2e ?? 0) < 0 ? "up" : ""}>{fmt.num(f.delta_kg_co2e, 0)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
            <p className="caveat impact-note" title={c.factors[0]?.source}>
              ΔC = ΔE<sub>elec</sub> × EF<sub>elec</sub> + ΔE<sub>gas</sub> × EF<sub>gas</sub>, DESNZ 2026 factors. Negative values mean use rises.
            </p>
          </>
        ) : (
          <p className="muted">Carbon cannot be estimated without an energy baseline.</p>
        )}
      </section>
      <section className="card impact-card" aria-labelledby="q4">
        <div className="card-h">
          <div>
            <span className="eyebrow" id="q4">4. Could it add value?</span>
            <h2 className="impact-h">Indicative value range</h2>
          </div>
          {v.rating_before && v.rating_after && <span className="badge">EPC {v.rating_before} &gt; {v.rating_after}</span>}
        </div>
        {v.available && v.value_range_gbp && v.uplift_pct ? (
          <>
            <div className="impact-fig">
              <strong>+{fmt.num(v.uplift_pct.low, 1)}–{fmt.num(v.uplift_pct.high, 1)}%</strong>
              <span>{fmt.gbp(lo)} to {fmt.gbp(hi)} after the plan</span>
            </div>
            <div className="vrange" aria-hidden="true">
              <div className="vrange-band" style={{ left: x(lo), width: `calc(${x(hi)} - ${x(lo)})` }} />
              <div className="vrange-pin" style={{ left: x(base) }} />
            </div>
            <div className="vrange-legend">
              <span><i className="pin" />Now {fmt.gbp(base)}</span>
              <span><i className="band" />After {fmt.gbp(lo)}–{fmt.gbp(hi)}</span>
            </div>
            <p className="caveat impact-note" title={v.caveat}>
              From HM Land Registry sales by EPC rating, baseline {v.baseline_source}. Not a valuation.
            </p>
          </>
        ) : (
          <p className="muted">{v.caveat || "Not enough information to estimate a value impact."}</p>
        )}
      </section>
    </div>
  );
}
