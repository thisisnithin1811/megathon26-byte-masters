"use client";

import type { ReactNode } from "react";
import { fmt, useEngine } from "@/lib/api";
import { shortLabel } from "@/components/report/chart-ticks";

/* eslint-disable @typescript-eslint/no-explicit-any */
type Any = any;

function MetricRow({ name, ours, base, metric, better }: { name: string; ours: number | undefined; base: number | undefined; metric: string; better: "lower" | "higher" }) {
  const win = ours != null && base != null && (better === "lower" ? ours < base : ours > base);
  const f = (v: number | undefined) => (v == null ? "–" : Math.abs(v) >= 100 ? fmt.num(v) : v.toFixed(3));
  return (
    <tr>
      <td>{name}</td>
      <td>{metric}</td>
      <td className="num"><b>{f(ours)}</b></td>
      <td className="num">{f(base)}</td>
      <td>{ours != null && base != null ? <span className={`badge ${win ? "ok" : "warn"}`}>{win ? "beats baseline" : "weaker"}</span> : "–"}</td>
    </tr>
  );
}

// One mapping as a small tile: a title, an optional note and its values as chips.
function Mapping({ title, note, items }: { title: string; note?: string; items: [ReactNode, ReactNode][] }) {
  return (
    <div className="map-tile">
      <h3>{title}</h3>
      {note && <p className="small">{note}</p>}
      <div className="map-chips">
        {items.map(([k, v], i) => <span key={i} className="map-chip"><span>{k}</span><b>{v}</b></span>)}
      </div>
    </div>
  );
}

const pairs = (o: Record<string, number>, unit = "") => Object.entries(o).map(([k, v]) => [fmt.title(k), `${v}${unit}`] as [string, string]);

export function Methodology() {
  const m = useEngine<Any>("methodology");
  const x = useEngine<Any>("metrics");
  const db = useEngine<Any>("db/status");
  const meth = m.data, met = x.data;
  const epc = met?.epc_metrics, need = met?.need_metrics, val = met?.value_metrics, pipe = met?.pipeline_eval;
  const weights = (meth?.weights ?? {}) as Record<string, number>;
  const maxW = Math.max(...Object.values(weights), 0.01);
  const bands = ((meth?.classification_bands ?? []) as [number, string][]).slice().sort((a, b) => a[0] - b[0]);
  const cal = met?.calibration_report;

  return (
    <main id="main">
      <div className="page-head">
        <div>
          <span className="eyebrow">Submission D, E and G</span>
          <h1 className="page-h">Methodology &amp; evaluation</h1>
          <p className="lead">Read live from the running engine.</p>
        </div>
      </div>
      {(m.error || x.error) && <p className="alert err">{m.error || x.error}</p>}

      <div className="meth-stack">
        <section className="card">
          <div className="card-h"><h2>Green Home Score weights</h2><span className="small">S = Σ wₖsₖ, weights add up to 100%</span></div>
          {meth ? (
            <>
              <div className="w-list">
                {Object.entries(weights).map(([k, w]) => (
                  <div key={k} className="w-row">
                    <span>{meth.labels[k]}</span>
                    <span className="w-bar"><i style={{ width: `${(100 * w) / maxW}%` }} /></span>
                    <b className="num">{Math.round(w * 100)}%</b>
                  </div>
                ))}
              </div>
              <h3 className="meth-sub">Classification bands</h3>
              <div className="band-scale">
                {bands.map(([lo, c], i) => {
                  const hi = i < bands.length - 1 ? bands[i + 1][0] - 1 : 100;
                  return (
                    <div key={c} className="pill" data-c={c} style={{ flex: hi - lo + 1 }}>
                      <b>{c}</b><span>{lo}–{hi}</span>
                    </div>
                  );
                })}
              </div>
            </>
          ) : <div className="skeleton" style={{ height: 240 }} />}
        </section>

        <section className="card">
          <div className="card-h"><h2>Sub-score mappings</h2><span className="small">A better state never scores lower (property-tested)</span></div>
          {meth ? (
            <div className="map-tiles">
              <Mapping title="EPC band to SAP midpoint" items={pairs(meth.mappings.epc_band_midpoint)} />
              <Mapping title="Energy intensity" note="Metered homes only; anchors are the NEED 5th and 95th percentiles."
                items={[["100 points at or below", `${meth.mappings.intensity_anchors_kwh_m2[0]} kWh/m²`], ["0 points at or above", `${meth.mappings.intensity_anchors_kwh_m2[1]} kWh/m²`]]} />
              <Mapping title="Loft insulation depth" note="Points by depth, interpolated between steps."
                items={(meth.mappings.loft_points as [number, number][]).map(([a, b]) => [`${a} mm`, `${b} pts`])} />
              <Mapping title="Walls" items={pairs(meth.mappings.wall_points, " pts")} />
              <Mapping title="Fabric share" note="How roof and walls combine into the insulation sub-score."
                items={[["Roof", `${Math.round(meth.mappings.roof_wall_share[0] * 100)}%`], ["Walls", `${Math.round(meth.mappings.roof_wall_share[1] * 100)}%`]]} />
              <Mapping title="Glazing" items={pairs(meth.mappings.glazing_points, " pts")} />
              <Mapping title="Heating controls" items={pairs(meth.mappings.control_points, " pts")} />
              <Mapping title="Heating seasonal efficiency" note="Delivered heat per kWh of fuel." items={pairs(meth.mappings.heating_seasonal_efficiency)} />
            </div>
          ) : <div className="skeleton" style={{ height: 240 }} />}
        </section>

        <section className="card">
          <div className="card-h"><h2>Held-out test metrics vs simple baselines</h2><span className="small">Property-level splits, so no home appears in two</span></div>
          {met ? (
            <div className="table-wrap" style={{ boxShadow: "none" }}>
              <table className="table compact">
                <thead><tr><th>Model</th><th>Metric</th><th className="num">Ours</th><th className="num">Baseline</th><th></th></tr></thead>
                <tbody>
                  <MetricRow name="EPC rating (SAP) model" metric="MAE, SAP points" ours={epc?.sap_model?.test?.mae} base={epc?.sap_model?.baseline_test?.mae} better="lower" />
                  <MetricRow name="EPC rating (SAP) model" metric="R²" ours={epc?.sap_model?.test?.r2} base={epc?.sap_model?.baseline_test?.r2} better="higher" />
                  <MetricRow name="Heating-demand model" metric="R²" ours={epc?.heatcost_model?.test?.r2} base={epc?.heatcost_model?.baseline_test?.r2} better="higher" />
                  {epc?.feasibility_models && Object.entries(epc.feasibility_models as Record<string, Any>).map(([k, v]) => (
                    <MetricRow key={k} name={`Relevance: ${fmt.title(k)}`} metric="ROC-AUC" ours={v.test_auc} base={v.rule_baseline_auc} better="higher" />
                  ))}
                  <MetricRow name="NEED electricity model" metric="MAE, kWh/yr" ours={need?.elec_model?.test?.mae} base={need?.elec_model?.baseline_test?.mae} better="lower" />
                  <MetricRow name="NEED gas model" metric="MAE, kWh/yr" ours={need?.gas_model?.test?.mae} base={need?.gas_model?.baseline_test?.mae} better="lower" />
                  <MetricRow name="Value model (5 hedonic)" metric="MAPE %" ours={val?.test?.mape_pct} base={val?.baseline_test?.mape_pct} better="lower" />
                  <MetricRow name="Value model (5 hedonic)" metric="R²" ours={val?.test?.r2} base={val?.baseline_test?.r2} better="higher" />
                  <MetricRow name="Improvement-potential ranking" metric="Spearman ρ vs EPC reference" ours={pipe?.improvement_potential_ranking?.spearman_ours_like_for_like_no_heat_pump} base={pipe?.improvement_potential_ranking?.spearman_baseline_rank_by_worse_sap} better="higher" />
                  <MetricRow name="Rating after retrofit" metric="MAE vs EPC potential, SAP" ours={pipe?.rating_after_vs_epc_potential?.mae_sap_points_full_plan} base={pipe?.rating_after_vs_epc_potential?.baseline_mae_no_change_predicted} better="lower" />
                </tbody>
              </table>
            </div>
          ) : <div className="skeleton" style={{ height: 300 }} />}
          {cal && (
            <div className="cal-tiles">
              {[["Loft insulation", cal.loft_insulation], ["Cavity wall insulation", cal.cavity_wall_insulation]].map(([n, c]: Any) => (
                <div key={n} className="map-tile">
                  <h3>Savings calibration: {n}</h3>
                  <div className="map-chips">
                    <span className="map-chip"><span>Modelled gas cut</span><b>{fmt.pct(100 * c.modelled_reduction_of_annual_gas)}</b></span>
                    <span className="map-chip"><span>NEED metered</span><b>{fmt.pct(100 * c.need_measured_reduction_of_annual_gas)}</b></span>
                    <span className="map-chip"><span>Factor k</span><b>{c.calibration_factor_k.toFixed(2)}</b></span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </section>

        <section className="card">
          <div className="card-h">
            <h2>AI assistant</h2>
            <span className={`badge ${meth?.llm?.enabled ? "ok" : "warn"}`}>{meth?.llm?.enabled ? "on" : "off, template fallback"}</span>
          </div>
          <ol className="meth-steps">
            <li><b>Engines calculate.</b> Score, savings, carbon and value all come from the models above.</li>
            <li><b>The AI explains.</b> It only writes about numbers already in the report.</li>
            <li><b>Every number is checked.</b> One that does not match gets one retry, then a fixed template is used.</li>
            <li><b>What-ifs stay grounded.</b> The AI only picks upgrades from a fixed list and the engines recalculate.</li>
          </ol>
          {met?.llm_live?.by_kind_generator?.length > 0 && (
            <>
              <h3 className="meth-sub">Live grounding log</h3>
              <div className="scroll-x">
                <table className="table compact">
                  <thead><tr><th>Kind</th><th>Written by</th><th className="num">Count</th><th className="num">Grounded %</th><th className="num">Time, ms</th></tr></thead>
                  <tbody>
                    {met.llm_live.by_kind_generator.map((r: Any) => (
                      <tr key={r.kind + r.generator}><td>{fmt.title(r.kind)}</td><td>{r.generator === "template" ? "Template" : "AI assistant"}</td><td className="num">{r.n}</td>
                        <td className="num">{r.avg_grounded_pct == null ? "–" : r.avg_grounded_pct.toFixed(1)}</td>
                        <td className="num">{r.avg_latency_ms == null ? "–" : Math.round(r.avg_latency_ms)}</td></tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </>
          )}
        </section>

        <section className="card">
          <div className="card-h"><h2>Emission factors</h2><span className="small">{meth && Object.values(meth.emission_factors as Record<string, Any>)[0]?.source}</span></div>
          {meth && (
            <div className="ef-tiles">
              {Object.entries(meth.emission_factors as Record<string, Any>).map(([fuel, f]) => (
                <div key={fuel} className="ef-tile">
                  <span>{fmt.title(fuel)}</span>
                  <strong>{f.kg_co2e_per_kwh}</strong>
                  <small>kg CO₂e per kWh, <span className="status" data-s={f.status}>{f.status}</span></small>
                </div>
              ))}
            </div>
          )}
          <h3 className="meth-sub">Database tables, created on first use</h3>
          {db.data?.enabled ? (
            db.data.table_groups ? (
              <>
                <div className="scroll-x">
                  <table className="table compact">
                    <thead><tr><th>Group</th><th>Tables</th><th>Created</th></tr></thead>
                    <tbody>
                      {db.data.table_groups.map((g: Any) => (
                        <tr key={g.group}><td><b>{g.group}</b></td><td className="small">{g.tables.join(", ") || "–"}</td><td className="small nowrap">{new Date(g.created_at).toLocaleString("en-GB")}</td></tr>
                      ))}
                    </tbody>
                  </table>
                </div>
                {db.data.groups_not_yet_created?.length > 0 && <p className="small">Not needed yet: {db.data.groups_not_yet_created.join(", ")}</p>}
              </>
            ) : <p className="alert err">{db.data.error}</p>
          ) : (
            <p className="small">{db.data?.reason ?? "Checking…"}</p>
          )}
        </section>

        {meth?.package_optimiser && (
          <section className="card">
            <div className="card-h"><h2>Budget-aware package optimiser</h2><span className="small">Whole packages, not single upgrades</span></div>
            <ol className="meth-steps">
              <li><b>Every combination.</b> All packages of the feasible upgrades are searched, which is exact for this catalogue.</li>
              <li><b>Simulated together.</b> Each package runs through the sequential savings engine, so interactions and electricity vs gas changes count.</li>
              <li><b>Costed.</b> EPC indicative costs, minus eligible grants; a package fits when its mid cost is within budget.</li>
              <li><b>Ranked.</b> Best trade-offs (Pareto), named picks, and a balanced score weighted by suitability.</li>
            </ol>
            <div className="map-tiles" style={{ marginTop: ".9rem" }}>
              <Mapping title="Balanced score weights" items={Object.entries(meth.package_optimiser.weights as Record<string, number>).map(([k, v]) => [fmt.title(k), `${Math.round(v * 100)}%`])} />
              <Mapping title="Suitability factor" items={Object.entries(meth.package_optimiser.suitability_factor as Record<string, number>).map(([k, v]) => [k, `× ${v}`])} />
              <Mapping title="Bill prices" note={meth.package_optimiser.unit_rates_source.split(" (")[0]}
                items={Object.entries(meth.package_optimiser.unit_rates_gbp_per_kwh as Record<string, number>).map(([k, v]) => [fmt.title(k), `${(v * 100).toFixed(2)}p/kWh`])} />
              <Mapping title="Grants" items={(meth.package_optimiser.grants as Any[]).map((g) => [g.name, `£${g.amount_gbp.toLocaleString("en-GB")}`])} />
            </div>
          </section>
        )}

        {meth && (
          <section className="card">
            <div className="card-h"><h2>Retrofit catalogue</h2><span className="small">Sources and assumptions per measure, in install order</span></div>
            <div className="table-wrap" style={{ boxShadow: "none" }}>
              <table className="table compact cat-table">
                <thead><tr><th className="num">Order</th><th>Retrofit</th><th>Indicative cost</th><th>Impact source</th></tr></thead>
                <tbody>
                  {(meth.retrofit_catalogue as Any[]).slice().sort((a, b) => a.install_order - b.install_order).map((r) => (
                    <tr key={r.id ?? r.retrofit_id}>
                      <td className="num">{r.install_order}</td>
                      <td><b title={r.name}>{shortLabel(r.name)}</b></td>
                      <td className="nowrap">{fmt.cost(r.indicative_cost_gbp)}</td>
                      <td className="small">{r.impact_source}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
        )}
      </div>
    </main>
  );
}
