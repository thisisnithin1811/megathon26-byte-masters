"use client";

import Link from "next/link";
import { useMemo, useState } from "react";
import { BAND_COLOR, fmt, useEngine } from "@/lib/api";
import type { PortfolioRow } from "@/lib/types";
import { shortLabel } from "@/components/report/chart-ticks";

// Lender view of the example book (demo homes + held-out EPC homes): which homes perform poorly, how much
// purchased energy their feasible upgrades could remove (improvement potential), and the payoff.
const ISSUE_LABEL: Record<string, string> = {
  HIGH_ENERGY_INTENSITY: "High kWh/m²",
  POOR_INSULATION: "Poor insulation",
  HIGH_CARBON_HEATING: "Old heating",
  POOR_GLAZING: "Single glazing",
  NO_RENEWABLES: "No renewables",
  LOW_EPC_RATING: "Low EPC rating",
  BASIC_CONTROLS: "Basic controls",
};
const CLASSES = ["Highly efficient", "Good", "Moderate", "Poor", "Very poor"];
type Sort = "potential" | "score" | "carbon";

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="pf-stat">
      <span>{label}</span>
      <strong>{value}</strong>
      {sub && <small>{sub}</small>}
    </div>
  );
}

export function Portfolio() {
  const all = useEngine<PortfolioRow[]>("portfolio");
  const [onlyPoor, setOnlyPoor] = useState(true);
  const [type, setType] = useState("");
  const [region, setRegion] = useState("");
  const [sort, setSort] = useState<Sort>("potential");
  const [q, setQ] = useState("");
  const data = all.data;

  const stats = useMemo(() => {
    const rows = data ?? [];
    const poor = rows.filter((r) => r.classification === "Poor" || r.classification === "Very poor");
    const avg = (xs: number[]) => (xs.length ? xs.reduce((a, b) => a + b, 0) / xs.length : null);
    const dist = Object.fromEntries(CLASSES.map((c) => [c, rows.filter((r) => r.classification === c).length]));
    return {
      total: rows.length, poor: poor.length, dist,
      avgNow: avg(rows.map((r) => r.score)),
      avgAfter: avg(rows.filter((r) => r.score_after != null).map((r) => r.score_after as number)),
      poorCarbon: poor.reduce((a, r) => a + (r.carbon_t_co2e_yr ?? 0), 0),
      poorKwh: poor.reduce((a, r) => a + (r.net_kwh_saving ?? 0), 0),
      types: [...new Set(rows.map((r) => r.property_type).filter(Boolean))] as string[],
      regions: [...new Set(rows.map((r) => r.region).filter(Boolean))].sort() as string[],
    };
  }, [data]);

  const rows = useMemo(() => {
    let r = (data ?? []).filter((x) =>
      (!onlyPoor || x.classification === "Poor" || x.classification === "Very poor") &&
      (!type || x.property_type === type) && (!region || x.region === region) &&
      (!q || `${x.label ?? ""} ${x.property_id} ${x.region ?? ""}`.toLowerCase().includes(q.toLowerCase())));
    const key: Record<Sort, (x: PortfolioRow) => number> = {
      potential: (x) => -(x.improvement_potential_pct ?? -1),
      score: (x) => x.score,
      carbon: (x) => -(x.carbon_t_co2e_yr ?? -1),
    };
    r = [...r].sort((a, b) => key[sort](a) - key[sort](b));
    return r;
  }, [data, onlyPoor, type, region, q, sort]);

  return (
    <main id="main">
      <div className="page-head">
        <div>
          <span className="eyebrow">Lender view</span>
          <h1 className="page-h">Which homes need help first?</h1>
          <p className="lead">Example homes ranked by improvement potential, poorest first.</p>
        </div>
      </div>

      {all.error && <p className="alert err">{all.error}</p>}

      {!data ? (
        <div className="skeleton" style={{ height: 160, marginBottom: "1rem" }} />
      ) : (
        <>
          <div className="pf-stats">
            <Stat label="Homes analysed" value={String(stats.total)} sub="demo + held-out EPC homes" />
            <Stat label="Poor or very poor" value={`${stats.poor}`} sub={`${stats.total ? Math.round((100 * stats.poor) / stats.total) : 0}% of the book`} />
            <Stat label="Average score" value={`${fmt.num(stats.avgNow)} > ${fmt.num(stats.avgAfter)}`} sub="today > with each home's plan" />
            <Stat label="CO₂e cut, poor homes" value={`${fmt.num(stats.poorCarbon, 0)} t/yr`} sub={`${fmt.num(stats.poorKwh / 1000, 0)} MWh less energy a year`} />
          </div>

          <section className="card" style={{ marginBottom: "1rem" }}>
            <div className="card-h"><h2>Score distribution</h2><span className="small">{stats.total} homes</span></div>
            <div className="pf-dist">
              {CLASSES.map((c, i) =>
                stats.dist[c] ? (
                  <div key={c} title={`${c}: ${stats.dist[c]}`} style={{ flex: stats.dist[c], background: `var(--r${i + 1})`, color: i === 2 ? "#1d2a29" : "#fff" }}>
                    {stats.dist[c]}
                  </div>
                ) : null,
              )}
            </div>
            <div className="pf-legend">
              {CLASSES.map((c) => <span key={c} className="pill" data-c={c}>{c} {stats.dist[c]}</span>)}
            </div>
          </section>
        </>
      )}

      <div className="pf-filters">
        <div className="tabs" role="group" aria-label="Which homes">
          <button className="tab" aria-pressed={onlyPoor} onClick={() => setOnlyPoor(true)}>Poor &amp; very poor</button>
          <button className="tab" aria-pressed={!onlyPoor} onClick={() => setOnlyPoor(false)}>All homes</button>
        </div>
        <select className="select" value={type} onChange={(e) => setType(e.target.value)} aria-label="Property type">
          <option value="">All types</option>
          {stats.types.map((t) => <option key={t} value={t}>{fmt.title(t)}</option>)}
        </select>
        <select className="select" value={region} onChange={(e) => setRegion(e.target.value)} aria-label="Region">
          <option value="">All regions</option>
          {stats.regions.map((r) => <option key={r} value={r}>{r}</option>)}
        </select>
        <select className="select" value={sort} onChange={(e) => setSort(e.target.value as Sort)} aria-label="Sort by">
          <option value="potential">Sort: improvement potential</option>
          <option value="score">Sort: lowest score first</option>
          <option value="carbon">Sort: biggest CO₂e cut</option>
        </select>
        <input className="input" placeholder="Search home or region" value={q} onChange={(e) => setQ(e.target.value)} />
        <span className="small">{rows.length} shown</span>
      </div>

      {!data ? (
        <div className="skeleton" style={{ height: 420 }} />
      ) : (
        <div className="table-wrap">
          <table className="table pf-table">
            <thead>
              <tr>
                <th>#</th><th>Home</th><th>EPC</th><th className="num">Score</th>
                <th>Improvement potential</th><th className="num">CO₂e cut</th><th className="num">Value</th>
                <th>Main issues</th><th>Start with</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r, i) => (
                <tr key={r.property_id}>
                  <td className="num muted">{i + 1}</td>
                  <td>
                    <Link className="rowlink" href={`/dashboard?pid=${encodeURIComponent(r.property_id)}`}>{r.label ?? r.property_id}</Link>
                    <div className="small">{fmt.title(r.property_type)}, {r.region ?? "–"}{r.source === "epc" ? " (EPC)" : " (demo)"}</div>
                  </td>
                  <td>
                    {r.epc_band ? (
                      <span className="band" data-b={r.epc_band} style={{ background: BAND_COLOR[r.epc_band] }}>{r.epc_band}</span>
                    ) : <span className="muted">n/a</span>}
                  </td>
                  <td className="num nowrap">
                    <b>{r.score}</b> &gt; <b>{r.score_after ?? r.score}</b>
                    <div><span className="pill" data-c={r.classification}>{r.classification}</span></div>
                  </td>
                  <td className="pf-ip">
                    {r.improvement_potential_pct == null ? (
                      <span className="badge warn" title="Baseline energy is zero or unavailable">unavailable</span>
                    ) : (
                      <>
                        <span className="pf-bar"><i style={{ width: `${Math.min(100, r.improvement_potential_pct)}%` }} /></span>
                        <b className="num">{fmt.pct(r.improvement_potential_pct)}</b>
                        {r.baseline_source === "modelled" && <span className="small"> modelled</span>}
                      </>
                    )}
                  </td>
                  <td className="num nowrap">{r.carbon_t_co2e_yr != null ? `${fmt.num(r.carbon_t_co2e_yr, 2)} t` : <span className="muted">n/a</span>}</td>
                  <td className="num nowrap">{r.value_uplift_pct ? `+${r.value_uplift_pct.low}–${r.value_uplift_pct.high}%` : <span className="muted">n/a</span>}</td>
                  <td>
                    <div className="pf-issues">
                      {r.key_issues.slice(0, 3).map((k) => <span key={k} className="badge">{ISSUE_LABEL[k] ?? k}</span>)}
                    </div>
                  </td>
                  <td className="small">{r.top_retrofits.slice(0, 3).map(shortLabel).join(" > ") || "Nothing needed"}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="caveat" style={{ marginTop: ".75rem" }}>
        Improvement potential = 100 × (E_baseline − E_after) / E_baseline, using only upgrades feasible for that home. Value is an indicative range, not a valuation.
      </p>
    </main>
  );
}
