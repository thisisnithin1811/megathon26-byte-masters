"use client";

import { CLASS_COLOR, fmt } from "@/lib/api";
import type { Report } from "@/lib/types";

export function ScoreGauge({ score, after, label }: { score: number; after?: number | null; label: string }) {
  const r = 84;
  const c = 2 * Math.PI * r;
  const arc = 0.75; // 270° gauge
  const len = c * arc;
  const off = (v: number) => len * (1 - Math.max(0, Math.min(100, v)) / 100);
  const color = CLASS_COLOR[label] ?? "var(--spruce)";
  return (
    <svg className="gauge" viewBox="0 0 210 210" role="img" aria-label={`Green Home Score ${score} out of 100, ${label}`}>
      <g transform="rotate(135 105 105)">
        <circle cx="105" cy="105" r={r} fill="none" stroke="var(--line)" strokeWidth="16" strokeDasharray={`${len} ${c}`} strokeLinecap="round" />
        {after != null && after > score && (
          <circle cx="105" cy="105" r={r} fill="none" stroke="var(--spruce-soft)" strokeWidth="16"
            strokeDasharray={`${len} ${c}`} strokeDashoffset={off(after)} strokeLinecap="round" className="gauge-arc" />
        )}
        <circle cx="105" cy="105" r={r} fill="none" stroke={color} strokeWidth="16"
          strokeDasharray={`${len} ${c}`} strokeDashoffset={off(score)} strokeLinecap="round" className="gauge-arc" />
      </g>
      <text x="105" y="112" textAnchor="middle" className="gauge-num">{score}</text>
      <text x="105" y="138" textAnchor="middle" className="gauge-out">out of 100</text>
      {after != null && after !== score && (
        <text x="105" y="190" textAnchor="middle" className="gauge-out" style={{ fill: "var(--spruce)", fontWeight: 700 }}>
          {after} after the plan
        </text>
      )}
    </svg>
  );
}

export function ScoreCard({ r }: { r: Report }) {
  const gs = r.green_home_score;
  const sv = r.package.savings;
  const ip = r.improvement_potential;
  const pv = r.property_value;
  const ranged = gs.score_range.low !== gs.score_range.high;
  return (
    <section className="card" aria-labelledby="q1">
      <div className="scorecard">
        <ScoreGauge score={gs.score} after={r.score_after.score} label={gs.classification} />
        <div>
          <span className="eyebrow" id="q1">1. How green is this home today?</span>
          <div className="score-class" style={{ color: CLASS_COLOR[gs.classification] }}>{gs.classification}</div>
          <p className="small" style={{ margin: ".25rem 0 0" }}>
            Score {fmt.num(gs.score_unrounded, 1)} before rounding
            {ranged && <>; could be {gs.score_range.low}–{gs.score_range.high} because some inputs were estimated</>}
            {r.poor_performance.is_poor && <>; <b style={{ color: "var(--r5)" }}>flagged as a poorly performing home</b></>}
          </p>
          <div className="kpis">
            <div className="kpi good">
              <strong>{ip.available ? fmt.pct(ip.pct) : "n/a"}</strong>
              <span>Improvement potential</span>
            </div>
            <div className={`kpi ${(sv.total_kwh ?? 0) >= 0 ? "good" : "up"}`}>
              <strong>{sv.total_kwh == null ? "n/a" : fmt.kwh(sv.total_kwh)}</strong>
              <span>Net saving / yr</span>
            </div>
            <div className="kpi good">
              <strong>{r.carbon.available ? `${fmt.num(r.carbon.total_t_co2e_yr, 2)} t` : "n/a"}</strong>
              <span>CO₂e cut / yr</span>
            </div>
            <div className="kpi">
              <strong>{pv.available && pv.uplift_pct ? `+${fmt.num(pv.uplift_pct.low, 1)}–${fmt.num(pv.uplift_pct.high, 1)}%` : "n/a"}</strong>
              <span>Indicative value</span>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

export function ComponentsCard({ r }: { r: Report }) {
  const gs = r.green_home_score;
  return (
    <section className="card">
      <div className="card-h">
        <h2>Why this score</h2>
        <span className="small">Points = weight × sub-score</span>
      </div>
      <div className="components">
        {gs.components.map((c) => (
          <div className="comp" key={c.key}>
            <div className="comp-name">
              {c.label.split(" (")[0]} <span className="comp-w">{Math.round(c.weight * 100)}%</span>
              {c.imputed && <span className="flag">estimated</span>}
            </div>
            <div className="comp-track" aria-hidden="true">
              <div className="comp-fill" style={{ width: `${c.sub_score}%` }} />
            </div>
            <div className="comp-pts">
              <b>{fmt.num(c.contribution, 1)}</b> / {Math.round(c.weight * 100)}
            </div>
            <div className="comp-input">
              {c.input_summary}, sub-score {fmt.num(c.sub_score, 0)}
            </div>
          </div>
        ))}
      </div>
      {r.poor_performance.key_issues.length > 0 && (
        <>
          <h3 style={{ fontSize: "1rem", margin: "1.25rem 0 .5rem" }}>Key issues</h3>
          <ul className="issues">
            {r.poor_performance.key_issues.map((i) => (
              <li key={i.code}>{i.text}</li>
            ))}
          </ul>
        </>
      )}
    </section>
  );
}
