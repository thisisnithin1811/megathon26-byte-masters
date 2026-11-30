"use client";

import Link from "next/link";
import { useEffect, useMemo, useState } from "react";
import { BAND_COLOR, engine, fmt, useEngine } from "@/lib/api";
import { LAST_PROPERTY_KEY, PROPERTY_EVENT } from "@/lib/home-context";
import type { PropertyListItem, Report } from "@/lib/types";
import { CarbonValueCards, EnergyCard } from "@/components/report/energy";
import { PlanCard } from "@/components/report/plan";
import { PackagesCard } from "@/components/report/packages";
import { HomeModelCard } from "@/components/examples/home-model-card";
import { ComponentsCard, ScoreCard } from "@/components/report/score";
import { DataNotes, ExplanationCard, ScenarioDelta, WhatIfPanel } from "@/components/report/side";

const LAST = LAST_PROPERTY_KEY;

const LAST_EXAMPLE = "ghs:last-example";
type Tab = "demo" | "epc";

// Initial example: ?pid= in the URL, else the last example opened, else the first demo home.
// The customer's own homes are not examples: they live on /my-home.
function initialPid(list: PropertyListItem[]): string | null {
  let want: string | null = null;
  if (typeof window !== "undefined") {
    want = new URLSearchParams(window.location.search).get("pid");
    if (!want) {
      try {
        want = window.localStorage.getItem(LAST_EXAMPLE);
      } catch {}
    }
  }
  return list.some((p) => p.property_id === want) ? want : (list.find((p) => p.source === "demo") ?? list[0])?.property_id ?? null;
}

export function Dashboard() {
  const all = useEngine<PropertyListItem[]>("properties");
  const examples = useMemo(() => (all.data ? all.data.filter((p) => p.source !== "mine") : null), [all.data]);
  const props = { ...all, data: examples };
  const [chosen, setChosen] = useState<string | null>(null);
  const pid = chosen ?? (examples ? initialPid(examples) : null);
  const rep = useEngine<Report>(pid ? `properties/${encodeURIComponent(pid)}/report` : null);
  // a report for another home (still loading the new one) is never shown
  const report = rep.data && rep.data.meta.property_id === pid ? rep.data : null;
  const loading = !report;
  const [wi, setWhatif] = useState<Report | null>(null);
  const whatif = wi && wi.meta.property_id === pid ? wi : null;
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);
  const error = rep.error || actionError;
  const setPid = (id: string) => {
    setChosen(id);
    setWhatif(null);
    setActionError(null);
  };

  useEffect(() => {
    if (!pid) return;
    try {
      window.localStorage.setItem(LAST, pid);
      window.localStorage.setItem(LAST_EXAMPLE, pid);
    } catch {}
    window.history.replaceState(null, "", `?pid=${encodeURIComponent(pid)}`);
    window.dispatchEvent(new CustomEvent(PROPERTY_EVENT, { detail: pid })); // tells the chat which home is open
  }, [pid]);

  async function remember(body: Record<string, unknown>) {
    if (!pid) return;
    setBusy(true);
    setActionError(null);
    try {
      await engine("me/memory", { method: "POST", body });
      rep.reload();
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function tryPackage(retrofits: string[]) {
    if (!pid) return;
    setBusy(true);
    setActionError(null);
    try {
      const r = await engine<Report>("whatif", { method: "POST", body: { property_id: pid, retrofits } });
      setWhatif(r);
      window.scrollTo({ top: 0, behavior: "smooth" });
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  const groups = useMemo(() => {
    const g: Record<Tab, PropertyListItem[]> = { demo: [], epc: [] };
    for (const p of examples ?? []) if (p.source === "demo" || p.source === "epc") g[p.source].push(p);
    return g;
  }, [examples]);

  const current = examples?.find((p) => p.property_id === pid);
  const tab: Tab = current?.source === "epc" ? "epc" : "demo";
  const switchTab = (t: Tab) => {
    if (t !== tab && groups[t][0]) setPid(groups[t][0].property_id);
  };
  const shown = whatif ?? report;

  return (
    <main id="main">
      <div className="dash-head">
        <div>
          <span className="eyebrow">Example homes</span>
          <h1>{current?.label ?? "Your home"}</h1>
          {report && (
            <ul className="facts">
              {report.property_summary.epc_band && (
                <li>
                  <span className="band" data-b={report.property_summary.epc_band}
                    style={{ background: BAND_COLOR[report.property_summary.epc_band], width: "1.2rem", height: "1.2rem", fontSize: ".7rem", marginRight: ".35rem" }}>
                    {report.property_summary.epc_band}
                  </span>
                  EPC {report.property_summary.epc_band_source}
                </li>
              )}
              <li>{fmt.title(report.property_summary.property_type)}</li>
              {report.property_summary.year_built && <li>Built {report.property_summary.year_built}</li>}
              {report.property_summary.floor_area_m2 && <li>{report.property_summary.floor_area_m2} m²</li>}
              {report.property_summary.region && <li>{report.property_summary.region}</li>}
              {report.property_summary.heating && <li>{fmt.title(report.property_summary.heating)}</li>}
            </ul>
          )}
          {current?.scenario && <p className="scenario-line"><b>Test scenario</b> {current.scenario}</p>}
        </div>
        <div className="example-picker">
          <div className="tabs" role="tablist" aria-label="Example sets" title={tab === "demo" ? "Synthetic homes, one per test scenario in the brief" : "Real EPC certificates from the held-out test split, address removed"}>
            <button role="tab" className="tab" aria-selected={tab === "demo"} onClick={() => switchTab("demo")}>
              Demo homes ({groups.demo.length})
            </button>
            <button role="tab" className="tab" aria-selected={tab === "epc"} onClick={() => switchTab("epc")}>
              Held-out EPC homes ({groups.epc.length})
            </button>
          </div>
          <div className="picker">
            <label className="small" htmlFor="pick">{tab === "demo" ? "Demo home" : "EPC home"}</label>
            <select id="pick" className="select" value={pid ?? ""} onChange={(e) => setPid(e.target.value)} disabled={!examples}>
              {groups[tab].map((p) => <option key={p.property_id} value={p.property_id}>{p.label}</option>)}
            </select>
            <Link className="btn sm" href="/my-home">Open my Home</Link>
          </div>
        </div>
      </div>

      {(props.error || error) && <p className="alert err">{props.error || error}</p>}

      {!shown || loading ? (
        <div className="dash">
          <div className="dash-main">
            <div className="skeleton" style={{ height: 260 }} />
            <div className="skeleton" style={{ height: 420 }} />
          </div>
          <div className="dash-side"><div className="skeleton" style={{ height: 320 }} /></div>
        </div>
      ) : (
        <div className="dash">
          <div className="dash-main">
            {whatif && (
              <p className="alert">
                Showing the what-if scenario <b>{whatif.scenario?.description}</b>. Every figure below was recalculated.{" "}
                <button className="linkbtn" onClick={() => setWhatif(null)}>Back to the full plan</button>
              </p>
            )}
            <ScoreCard r={shown} />
            {pid && <HomeModelCard pid={pid} />}
            <ComponentsCard r={shown} />
            <PlanCard
              r={shown}
              busy={busy}
              onReject={whatif ? undefined : (id) => remember({ rejected_retrofits: [id], note: `Not interested in ${id}` })}
              onDone={whatif ? undefined : (id) => remember({ completed_retrofits: [{ retrofit: id, completion_date: new Date().toISOString().slice(0, 10) }] })}
            />
            {!whatif && report?.packages && (
              <PackagesCard key={report.meta.report_id} base={report} busy={busy} onTry={tryPackage} />
            )}
            <EnergyCard r={shown} />
            <CarbonValueCards r={shown} />
          </div>
          <aside className="dash-side">
            <ExplanationCard r={shown} title={whatif ? "What the new numbers mean" : "Your report in plain words"} />
            {whatif && report && <ScenarioDelta base={report} wi={whatif} />}
            {report && <WhatIfPanel key={report.meta.report_id} base={report} onResult={setWhatif} busy={busy} setBusy={setBusy} />}
            {report && (report.customer_memory.rejected_retrofits.length > 0 || report.customer_memory.effect.length > 0) && (
              <section className="card flat">
                <div className="card-h"><h3>Remembered about you</h3><Link className="small" href="/history">See timeline</Link></div>
                <ul className="issues" style={{ marginBottom: ".5rem" }}>
                  {report.customer_memory.effect.map((e) => <li key={e}>{e}</li>)}
                </ul>
                {report.customer_memory.rejected_retrofits.map((id) => (
                  <button key={id} className="linkbtn" style={{ marginRight: ".8rem" }} disabled={busy}
                    onClick={() => remember({ restored_retrofits: [id] })}>
                    Consider {fmt.title(id)} again
                  </button>
                ))}
              </section>
            )}
            <DataNotes r={shown} />
          </aside>
        </div>
      )}
    </main>
  );
}
