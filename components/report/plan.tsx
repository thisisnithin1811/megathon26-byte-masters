"use client";

import { fmt } from "@/lib/api";
import type { FuelKwh, Report } from "@/lib/types";

function Delta({ label, v }: { label: string; v: number | null }) {
  if (v == null) return <span>{label}: n/a</span>;
  if (Math.round(v) === 0) return <span>{label}: no change</span>;
  return (
    <span>
      {label}:{" "}
      <span className={v > 0 ? "down" : "up"}>
        {v > 0 ? "−" : "+"}
        {fmt.kwh(Math.abs(v))}
      </span>
    </span>
  );
}

export function SavingFigs({ s }: { s: FuelKwh }) {
  return (
    <div className="step-figs">
      <Delta label="Electricity" v={s.electricity_kwh} />
      <Delta label="Gas" v={s.gas_kwh} />
      <span className="muted">Net {s.total_kwh == null ? "n/a" : fmt.kwh(s.total_kwh)} saved on its own</span>
    </div>
  );
}

export function PlanCard({
  r,
  onReject,
  onDone,
  busy,
}: {
  r: Report;
  onReject?: (id: string) => void;
  onDone?: (id: string) => void;
  busy?: boolean;
}) {
  const inPlan = new Set(r.package.retrofits);
  return (
    <section className="card" aria-labelledby="q2">
      <div className="card-h">
        <div>
          <span className="eyebrow" id="q2">2. What should I improve?</span>
          <h2 style={{ fontSize: "1.25rem", marginTop: ".2rem" }}>Feasible upgrades, in install order</h2>
          {r.package.basis && r.package.basis !== "all feasible upgrades" && (
            <p className="small" style={{ margin: ".2rem 0 0" }}>Plan: {r.package.basis}</p>
          )}
        </div>
        <span className="badge">{r.recommendations.length} feasible, {r.excluded_retrofits.length} ruled out</span>
      </div>
      {r.recommendations.length === 0 ? (
        <p className="muted">No upgrade in the catalogue suits this home.</p>
      ) : (
        <ol className="plan">
          {r.recommendations.map((x) => (
            <li key={x.retrofit_id} className={`step ${inPlan.has(x.retrofit_id) ? "" : "out"}`}>
              <div>
                <div className="step-head">
                  <span className="step-name">{x.name}</span>
                  <span className={`suit suit-${x.suitability}`}>{x.suitability}</span>
                  {!inPlan.has(x.retrofit_id) && <span className="badge">not in this plan</span>}
                  {x.indicative_cost_gbp && (
                    <span className="badge">{fmt.cost(x.indicative_cost_gbp)}</span>
                  )}
                </div>
                <p>{x.reason}</p>
                <p className="why-order">{x.order_rationale}</p>
                <SavingFigs s={x.individual_saving} />
                {(onReject || onDone) && (
                  <div className="step-actions">
                    {onReject && (
                      <button className="linkbtn" disabled={busy} onClick={() => onReject(x.retrofit_id)}>
                        Not for me (remember this)
                      </button>
                    )}
                    {onDone && (
                      <button className="linkbtn" disabled={busy} onClick={() => onDone(x.retrofit_id)}>
                        I&apos;ve already done this
                      </button>
                    )}
                  </div>
                )}
              </div>
            </li>
          ))}
        </ol>
      )}
      {r.excluded_retrofits.length > 0 && (
        <details className="excluded">
          <summary>Why other upgrades were ruled out ({r.excluded_retrofits.length})</summary>
          <ul>
            {r.excluded_retrofits.map((x) => (
              <li key={x.retrofit_id}>
                <b>{x.name}</b>: {x.reason}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}
