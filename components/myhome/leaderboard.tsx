"use client";

import Link from "next/link";
import { useState } from "react";
import { fmt, useEngine } from "@/lib/api";
import type { Leaderboard as Board, MyHomeListItem, ScopeRank } from "@/lib/types";

type Scope = "district" | "region" | "all";
const SCOPES: Scope[] = ["district", "region", "all"];
const SCOPE_NAME: Record<Scope, string> = { district: "Postcode district", region: "Region", all: "All homes" };

const plural = (n: number, word: string) => `${n.toLocaleString("en-GB")} ${word}${n === 1 ? "" : "s"}`;

function Medal({ rank }: { rank: number }) {
  return <span className={`medal m${rank <= 3 ? rank : 0}`}>{rank}</span>;
}

function RankTile({ scope, r, active, onPick }: { scope: Scope; r: ScopeRank; active: boolean; onPick: () => void }) {
  return (
    <button className={`rank-tile ${active ? "active" : ""}`} onClick={onPick} aria-pressed={active}>
      <span className="rank-tile-scope">{SCOPE_NAME[scope]}</span>
      <span className="rank-tile-label">{r.label.replace(/^postcode district /, "")}</span>
      <strong>{r.score ? `#${r.score.rank}` : "–"}<small> of {plural(r.homes, "home")}</small></strong>
      <span className="small">by Green Home Score{r.score?.tied ? " (tied)" : ""}</span>
    </button>
  );
}

export function Leaderboard() {
  const homes = useEngine<MyHomeListItem[]>("me/homes");
  const [scope, setScope] = useState<Scope | null>(null); // null: the engine picks your neighbourhood's scope
  const pid = homes.data?.[0]?.property_id ?? null; // one home per account
  const q = new URLSearchParams();
  if (pid) q.set("property_id", pid);
  if (scope) q.set("scope", scope);
  const board = useEngine<Board>(homes.data && homes.data.length ? `me/leaderboard?${q.toString()}` : null);
  const b = board.data;
  const active: Scope | null = b?.scope ?? scope;

  return (
    <main id="main">
      <div className="page-head">
        <div>
          <span className="eyebrow">Leaderboard</span>
          <h1 className="page-h">Greenest homes near you</h1>
          <p className="lead">
            Ranked by overall Green Home Score, including anonymised EPC homes.
          </p>
        </div>
      </div>

      {homes.data && homes.data.length === 0 && (
        <p className="alert">Add your home first to join the leaderboard. <Link className="rowlink" href="/assess">Add my home</Link></p>
      )}
      {(homes.error || board.error) && <p className="alert err">{homes.error || board.error}</p>}

      {b && (
        <div className="rank-tiles">
          {SCOPES.map((s) => (
            <RankTile key={s} scope={s} r={b.ranks[s]} active={active === s} onPick={() => setScope(s)} />
          ))}
        </div>
      )}

      {homes.data && homes.data.length > 0 && (
        <div className="lb-toolbar">
          <div className="tabs" role="tablist" aria-label="Area">
            {SCOPES.map((s) => (
              <button key={s} role="tab" className="tab" aria-selected={active === s} onClick={() => setScope(s)}>{SCOPE_NAME[s]}</button>
            ))}
          </div>
        </div>
      )}

      {b && (b.you.score || b.you.points) && (
        <section className="lb-you" aria-label={`Your two rankings in ${b.label}`}>
          <div className="kpi">
            <span>Green Home Score rank, {b.label}</span>
            <strong>{b.you.score ? `#${b.you.score.rank}` : "–"}<small> of {plural(b.you.score?.of ?? 0, "home")}</small></strong>
            <p className="small">Every home in this area, including anonymised EPC homes.{b.you.score?.tied ? " Tied scores share a rank." : ""}</p>
          </div>
          <div className="kpi">
            <span>Green points rank, {b.label}</span>
            <strong>
              {b.you.points ? `#${b.you.points.rank}` : "–"}
              <small> of {plural(b.you.points?.of ?? 0, "customer")}</small>
            </strong>
            <p className="small">
              {b.you.points ? `${b.you.points.points.toLocaleString("en-GB")} green points. ` : ""}
              Only customers who mark upgrades as done on My home
              {b.you.points && b.you.points.of === 1 ? " (so far that is just you here)." : "."}
            </p>
          </div>
        </section>
      )}

      {b?.sparse.is_sparse && (
        <p className="alert">
          {b.sparse.message}
          {b.sparse.suggest && (
            <> <button className="linkbtn" onClick={() => setScope(b.sparse.suggest)}>See {SCOPE_NAME[b.sparse.suggest].toLowerCase()} instead</button></>
          )}
        </p>
      )}

      {!b ? (
        homes.data && homes.data.length === 0 ? null : <div className="skeleton" style={{ height: 420 }} />
      ) : (
        <section className="card">
          <div className="card-h">
            <h2>Ranked by Green Home Score, {b.label}</h2>
            {b.you.score && <span className="badge ok">You: #{b.you.score.rank} of {plural(b.you.score.of, "home")} by score</span>}
          </div>
          <div className="table-wrap" style={{ boxShadow: "none" }}>
            <table className="table compact lb-table">
              <thead>
                <tr><th>#</th><th>Home</th><th>Type</th><th>Class</th><th className="num">Score</th><th className="num">Upgrades</th><th className="num">Green points</th></tr>
              </thead>
              <tbody>
                {b.score_board.map((r, i) =>
                  r.gap ? (
                    <tr key={`g${i}`} className="gap-row" aria-hidden="true"><td colSpan={7}>…</td></tr>
                  ) : (
                    <tr key={i} className={r.you ? "you-row" : ""}>
                      <td><Medal rank={r.rank} /></td>
                      <td>
                        <b>{r.who}</b>
                        <span className={`badge ${r.kind === "epc" ? "" : "ok"}`} style={{ marginLeft: ".4rem" }}>{r.kind === "epc" ? "EPC home" : r.level}</span>
                      </td>
                      <td>{fmt.title(r.property_type)}</td>
                      <td>{r.classification ? <span className="pill" data-c={r.classification}>{r.classification}</span> : "Not rated"}</td>
                      <td className="num"><b>{r.score}</b></td>
                      <td className="num">{r.retrofits_applied}</td>
                      <td className="num">{r.points.toLocaleString("en-GB")}</td>
                    </tr>
                  ),
                )}
              </tbody>
            </table>
          </div>
          <p className="caveat" style={{ marginTop: ".75rem" }}>{b.rule}. {b.note}</p>
        </section>
      )}
    </main>
  );
}
