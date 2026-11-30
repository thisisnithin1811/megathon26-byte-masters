"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { engine, fmt, useEngine } from "@/lib/api";
import { LAST_PROPERTY_KEY, PROPERTY_EVENT } from "@/lib/home-context";
import type { MyHomeDashboard, MyHomeListItem, RetrofitOption } from "@/lib/types";
import { CarbonValueCards, EnergyCard } from "@/components/report/energy";
import { SavingFigs } from "@/components/report/plan";
import { ComponentsCard, ScoreGauge } from "@/components/report/score";
import { DigitalTwin } from "./digital-twin";
import { PackagesCard } from "@/components/report/packages";
import { LevelTimeline } from "./level-timeline";


function today(): string {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
}

const plural = (n: number, word: string) => `${n.toLocaleString("en-GB")} ${word}${n === 1 ? "" : "s"}`;

function GameCard({ d }: { d: MyHomeDashboard }) {
  const g = d.game;
  const n = d.applied.length;
  // where the points come from: every figure is the engine's breakdown for this home
  const parts = [
    { key: "retrofits", pts: g.breakdown.retrofits, what: `${plural(n, "upgrade")} done` },
    { key: "score", pts: g.breakdown.score_gain, what: `+${plural(g.score_gain, "score point")}` },
    { key: "carbon", pts: g.breakdown.carbon, what: `${fmt.num(g.carbon_saved_kg)} kg CO₂e cut a year` },
  ];
  const { points: byPoints, score: byScore } = d.rank;
  return (
    <section className="card game-card">
      <div className="card-h">
        <div>
          <span className="eyebrow">Green points</span>
          <div className="game-level">
            <span className="game-level-name">{g.level.name}</span>
            <strong className="game-points">{g.points.toLocaleString("en-GB")}</strong>
            <span className="small">points</span>
          </div>
        </div>
        <Link className="btn ghost sm" href={`/leaderboard?pid=${encodeURIComponent(d.property_id)}`}>See leaderboard</Link>
      </div>
      <LevelTimeline g={g} />
      <div className="game-parts">
        {parts.map((p) => (
          <div key={p.key} className="kpi">
            <strong>+{p.pts.toLocaleString("en-GB")}<small> pts</small></strong>
            <span>{p.what}</span>
          </div>
        ))}
      </div>
      {(byPoints || byScore) && (
        <div className="game-ranks">
          <span className="game-ranks-h">Ranks in {d.rank.label}</span>
          {byPoints && (
            <div><strong>#{byPoints.rank}</strong><span>of {plural(byPoints.of, "customer")} by green points</span></div>
          )}
          {byScore && (
            <div><strong>#{byScore.rank}</strong><span>of {plural(byScore.of, "home")} by Green Home Score</span></div>
          )}
        </div>
      )}
      {g.badges.length > 0 && (
        <div className="badges">
          {g.badges.map((b) => (
            <span key={b.id} className="game-badge on" title={b.description}>{b.name}</span>
          ))}
        </div>
      )}
    </section>
  );
}

function OptionRow({ o, busy, onApply, onUndo }: {
  o: RetrofitOption; busy: boolean;
  onApply: (id: string, date: string, cost: string) => void; onUndo: (id: string) => void;
}) {
  const [open, setOpen] = useState(false);
  const [date, setDate] = useState(today());
  const [cost, setCost] = useState("");
  return (
    <li className={`tracker-row ${o.applied ? "done" : ""}`}>
      <div className="tracker-main">
        <div className="step-head">
          <span className="tracker-check" aria-hidden="true">{o.applied ? "✓" : ""}</span>
          <span className="step-name">{o.name}</span>
          <span className={`suit suit-${o.suitability}`}>{o.suitability}</span>
          {o.indicative_cost_gbp && <span className="badge">{fmt.cost(o.indicative_cost_gbp)}</span>}
        </div>
        {o.applied ? (
          <p className="small" style={{ margin: ".3rem 0 0" }}>
            Applied {o.applied_on ?? ""}{o.cost_gbp != null ? `, you paid ${fmt.gbp(o.cost_gbp)}` : ""}
          </p>
        ) : (
          <>
            <p className="small" style={{ margin: ".3rem 0 0" }}>{o.reason}</p>
            <SavingFigs s={o.individual_saving} />
          </>
        )}
        {open && !o.applied && (
          <form className="tracker-form" onSubmit={(e) => { e.preventDefault(); onApply(o.retrofit_id, date, cost); setOpen(false); }}>
            <label className="field"><span>Date applied</span>
              <input className="input" type="date" value={date} max={today()} onChange={(e) => setDate(e.target.value)} required />
            </label>
            <label className="field"><span>What it cost (£, optional)</span>
              <input className="input" type="number" min={0} step={10} value={cost} onChange={(e) => setCost(e.target.value)} />
            </label>
            <button className="btn sm" disabled={busy}>Save</button>
            <button type="button" className="linkbtn" onClick={() => setOpen(false)}>Cancel</button>
          </form>
        )}
      </div>
      <div>
        {o.applied ? (
          <button className="linkbtn" disabled={busy} onClick={() => onUndo(o.retrofit_id)}>Undo</button>
        ) : !open && (
          <button className="btn sm" disabled={busy} onClick={() => setOpen(true)}>Mark as applied</button>
        )}
      </div>
    </li>
  );
}

export function MyHome() {
  const homes = useEngine<MyHomeListItem[]>("me/homes");
  const pid = homes.data?.[0]?.property_id ?? null; // one home per account
  const dash = useEngine<MyHomeDashboard>(pid ? `me/homes/${encodeURIComponent(pid)}` : null);
  const d = dash.data && dash.data.property_id === pid ? dash.data : null;
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    if (!pid) return;
    try {
      window.localStorage.setItem(LAST_PROPERTY_KEY, pid);
    } catch {}
    window.history.replaceState(null, "", `?pid=${encodeURIComponent(pid)}`);
    window.dispatchEvent(new CustomEvent(PROPERTY_EVENT, { detail: pid }));
  }, [pid]);

  async function act(run: () => Promise<MyHomeDashboard>) {
    setBusy(true);
    setErr(null);
    try {
      dash.setData(await run());
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  const apply = (id: string, date: string, cost: string) =>
    act(() => engine<MyHomeDashboard>(`me/homes/${encodeURIComponent(pid!)}/retrofits`, {
      method: "POST", body: { retrofit_id: id, applied_on: date, cost_gbp: cost === "" ? null : Number(cost) },
    }));
  const undo = (id: string) =>
    act(() => engine<MyHomeDashboard>(`me/homes/${encodeURIComponent(pid!)}/retrofits/${id}`, { method: "DELETE" }));

  if (homes.data && homes.data.length === 0) {
    return (
      <main id="main">
        <div className="page-head"><div>
          <span className="eyebrow">My home</span>
          <h1 className="page-h">Add your home to get started</h1>
          <p className="lead">One home per account. Add it, track your upgrades and earn green points.</p>
        </div></div>
        <Link className="btn" href="/assess">Add my home</Link>
      </main>
    );
  }

  const report = d?.now ?? d?.baseline;
  return (
    <main id="main">
      <div className="dash-head">
        <div>
          <span className="eyebrow">My home</span>
          <h1>{d?.label ?? "Your home"}</h1>
          {d && (
            <ul className="facts">
              <li>{fmt.title(d.baseline.property_summary.property_type)}</li>
              {d.neighbourhood.district && <li>{d.neighbourhood.district}</li>}
              {d.neighbourhood.region && <li>{d.neighbourhood.region}</li>}
              <li>{d.applied.length} of {d.options.length} upgrades applied</li>
            </ul>
          )}
        </div>
        <Link className="btn ghost sm" href="/assess">Edit home details</Link>
      </div>

      {(homes.error || dash.error || err) && <p className="alert err">{homes.error || dash.error || err}</p>}

      {!d ? (
        <div className="myhome-top">
          <div className="skeleton" style={{ height: 460 }} />
          <div className="skeleton" style={{ height: 460 }} />
        </div>
      ) : (
        <div className="grid" style={{ gap: "1.5rem" }}>
          <DigitalTwin propertyId={d.property_id} revision={d.applied.map((a) => a.retrofit_id).sort().join(",")} />

          <div className="myhome-pair">
            <GameCard d={d} />

          <section className="card myhome-score">
            <div className="scorecard">
              <ScoreGauge score={d.game.score_baseline} after={d.game.score_now} label={d.baseline.green_home_score.classification} />
              <div>
                <span className="eyebrow">Your Green Home Score</span>
                <div className="score-class">
                  {d.game.score_baseline}{d.now ? ` > ${d.game.score_now}` : ""} out of 100
                </div>
                <p className="small">
                  {d.now
                    ? `${d.now.score_after.classification} with ${plural(d.applied.length, "upgrade")} done (was ${d.baseline.green_home_score.classification}).`
                    : `${d.baseline.green_home_score.classification}. The full plan could take it to ${d.baseline.score_after.score} (${d.baseline.score_after.classification}).`}
                </p>
                {(() => {
                  // after upgrades: what they achieved; before: what the full plan could do (both from the engines)
                  const r = d.now ?? d.baseline;
                  const tag = d.now ? "so far" : "full plan";
                  const up = r.property_value.uplift_pct;
                  return (
                    <>
                      <span className="kpi-tag">{tag === "so far" ? "Achieved so far" : "With the full plan"}</span>
                      <div className="kpis kpis-3">
                        <div className="kpi good"><strong>{fmt.kwh(r.package.savings.total_kwh)}</strong><span>Saved a year</span></div>
                        <div className="kpi good"><strong>{fmt.num(r.carbon.total_t_co2e_yr, 2)} t</strong><span>CO₂e cut a year</span></div>
                        <div className="kpi"><strong>{up ? `+${up.low}–${up.high}%` : "n/a"}</strong><span>Indicative value</span></div>
                      </div>
                    </>
                  );
                })()}
              </div>
            </div>
          </section>
          </div>

          <section className="card">
            <div className="card-h">
              <div>
                <span className="eyebrow">Retrofit tracker</span>
                <h2 style={{ fontSize: "1.25rem", marginTop: ".2rem" }}>Upgrades that suit your home</h2>
              </div>
              <span className="badge ok">{d.applied.length} applied</span>
            </div>
            {d.options.length === 0 ? (
              <p className="muted">No upgrade in the catalogue suits this home.</p>
            ) : (
              <ul className="tracker">
                {d.options.map((o) => <OptionRow key={o.retrofit_id} o={o} busy={busy} onApply={apply} onUndo={undo} />)}
              </ul>
            )}
          </section>

          {d.baseline.packages && (
            <PackagesCard key={`${d.baseline.meta.report_id}`} base={d.baseline} canSave busy={busy} onSaved={() => dash.reload()} />
          )}

          <ComponentsCard r={d.baseline} />
          {report && d.now && <EnergyCard r={d.now} />}
          {report && d.now && <CarbonValueCards r={d.now} />}
        </div>
      )}
    </main>
  );
}
