"use client";

import { useRouter } from "next/navigation";
import { useMemo, useState } from "react";
import { engine, useEngine } from "@/lib/api";
import type { MyHomeListItem, Report } from "@/lib/types";

const REGIONS = ["North East", "North West", "Yorkshire and The Humber", "East Midlands", "West Midlands", "East of England",
  "London", "South East", "South West", "Wales"];

type Opt = [string, string];
const PTYPES: Opt[] = [["detached", "Detached house"], ["semi_detached", "Semi-detached house"], ["terraced", "Terraced house"], ["flat", "Flat"], ["bungalow", "Bungalow"]];
const HEATING: Opt[] = [["condensing_gas_boiler", "Gas boiler (condensing)"], ["non_condensing_gas_boiler", "Gas boiler (older, non-condensing)"],
  ["heat_pump", "Heat pump"], ["electric_storage", "Electric storage heaters"], ["direct_electric", "Direct electric heaters"],
  ["oil_boiler", "Oil boiler"], ["lpg_boiler", "LPG boiler"], ["community", "Community heating"], ["solid_fuel", "Solid fuel"], ["other", "Other"]];
const FUEL_OF: Record<string, string> = { condensing_gas_boiler: "gas", non_condensing_gas_boiler: "gas", heat_pump: "electricity",
  electric_storage: "electricity", direct_electric: "electricity", oil_boiler: "oil", lpg_boiler: "lpg", community: "community", solid_fuel: "solid", other: "none" };
const ROOF: Opt[] = [["pitched", "Pitched roof with loft"], ["flat", "Flat roof"], ["dwelling_above", "Another home above"], ["unknown", "Not sure"]];
const WALLS: Opt[] = [["cavity_unfilled", "Cavity, not filled"], ["cavity_filled", "Cavity, filled"], ["solid_uninsulated", "Solid, not insulated"],
  ["solid_insulated", "Solid, insulated"], ["unknown", "Not sure"]];
const GLAZING: Opt[] = [["single", "Single"], ["secondary", "Secondary"], ["partial_double", "Partly double"], ["double", "Double"], ["triple", "Triple"], ["unknown", "Not sure"]];
const CONTROLS: Opt[] = [["none", "None"], ["programmer", "Timer only"], ["programmer_roomstat", "Timer + room thermostat"],
  ["programmer_roomstat_trvs", "Timer + thermostat + TRVs"], ["smart_thermostat", "Smart thermostat"], ["smart_zoned", "Smart zoned"], ["unknown", "Not sure"]];

function lastMonths(n: number): string[] {
  const out: string[] = [];
  const d = new Date();
  d.setDate(1);
  for (let i = n; i >= 1; i--) {
    const m = new Date(d.getFullYear(), d.getMonth() - i, 1);
    out.push(`${m.getFullYear()}-${String(m.getMonth() + 1).padStart(2, "0")}`);
  }
  return out;
}

// Seasonal shape used only to pre-fill the example; real users type their own readings.
const GAS_SHAPE = [0.16, 0.14, 0.12, 0.08, 0.05, 0.03, 0.025, 0.025, 0.04, 0.08, 0.12, 0.155];

/* eslint-disable @typescript-eslint/no-explicit-any */
const DEFAULTS = {
  label: "My home", property_type: "semi_detached", year_built: "1965", floor_area_m2: "90", bedrooms: "3",
  region: "North West", postcode_district: "", band: "", sap: "", heating: "condensing_gas_boiler", boiler_age: "",
  roof_type: "pitched", loft_mm: "100", wall_type: "cavity_unfilled", glazing: "double", glazed_pct: "100",
  pv_kwp: "0", solar_thermal: false, controls: "programmer_roomstat", value: "",
  listed: false, conservation: false, outdoor: true, orientation: "south",
};
type Fields = typeof DEFAULTS;
const str = (v: unknown, fallback: string) => (v === null || v === undefined || v === "" ? fallback : String(v));

// The saved home -> form fields (so "Home details" edits the one home instead of adding another).
function fromHome(p: any): Fields {
  if (!p) return DEFAULTS;
  const ins = p.insulation ?? {}, gl = p.glazing ?? {}, ren = p.renewables ?? {}, heat = p.heating ?? {}, con = p.constraints ?? {};
  return {
    label: str(p.display_name, DEFAULTS.label), property_type: str(p.property_type, DEFAULTS.property_type),
    year_built: str(p.year_built, ""), floor_area_m2: str(p.floor_area_m2, ""), bedrooms: str(p.bedrooms, ""),
    region: str(p.region, DEFAULTS.region), postcode_district: str(p.postcode_district, ""),
    band: str(p.energy_rating?.band, ""), sap: str(p.energy_rating?.sap_score, ""),
    heating: str(heat.system, DEFAULTS.heating), boiler_age: str(heat.boiler_age_years, ""),
    roof_type: str(ins.roof_type, "unknown"), loft_mm: str(ins.loft_mm, ""), wall_type: str(ins.wall_type, "unknown"),
    glazing: str(gl.type, "unknown"), glazed_pct: str(gl.glazed_proportion_pct, ""),
    pv_kwp: str(ren.solar_pv_kwp, "0"), solar_thermal: Boolean(ren.solar_thermal), controls: str(p.smart_controls, "unknown"),
    value: str(p.current_value?.estimate_gbp, ""), listed: Boolean(con.listed_building), conservation: Boolean(con.conservation_area),
    outdoor: con.outdoor_space_for_heat_pump !== false, orientation: str(con.roof_orientation, "unknown"),
  };
}

function usageFrom(p: any, months: string[], key: "electricity_kwh" | "gas_kwh"): string[] {
  const by = new Map<string, any>((p?.energy_usage ?? []).map((r: any) => [r.month, r]));
  return months.map((m) => str(by.get(m)?.[key], ""));
}

// Loads the customer's one home (if any) and opens the form on it.
export function AssessForm() {
  const homes = useEngine<MyHomeListItem[]>("me/homes");
  const id = homes.data?.[0]?.property_id ?? null;
  const home = useEngine<any>(id ? `properties/${encodeURIComponent(id)}` : null);
  if (homes.error) return <p className="alert err">{homes.error}</p>;
  if (!homes.data || (id && !home.data)) return <div className="skeleton" style={{ height: 520 }} />;
  return <HomeForm key={id ?? "new"} existing={id ? home.data : null} />;
}

function HomeForm({ existing }: { existing: any | null }) {
  const router = useRouter();
  const months = useMemo(() => lastMonths(12), []);
  const [f, setF] = useState<Fields>(() => fromHome(existing));
  const [elec, setElec] = useState<string[]>(() => usageFrom(existing, months, "electricity_kwh"));
  const [gas, setGas] = useState<string[]>(() => usageFrom(existing, months, "gas_kwh"));
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const set = (k: keyof typeof f) => (e: { target: { value: string; checked?: boolean; type?: string } }) =>
    setF({ ...f, [k]: e.target.type === "checkbox" ? Boolean(e.target.checked) : e.target.value });
  const num = (s: string) => (s.trim() === "" ? null : Number(s));

  function example() {
    setF({ ...f, label: "Example: 1930s semi", property_type: "semi_detached", year_built: "1934", floor_area_m2: "92",
      region: "North West", postcode_district: "M20", band: "E", heating: "non_condensing_gas_boiler", roof_type: "pitched",
      loft_mm: "50", wall_type: "cavity_unfilled", glazing: "single", glazed_pct: "0", controls: "programmer", value: "285000" });
    const now = new Date().getMonth();
    setElec(months.map((_, i) => String(Math.round(300 + 80 * Math.cos(((i + now + 1) % 12) / 12 * 2 * Math.PI)))));
    setGas(months.map((_, i) => String(Math.round(15000 * GAS_SHAPE[(i + now + 1) % 12]))));
  }

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setErr(null);
    // one home per customer: editing keeps its id (and its tracked upgrades and points)
    const id = existing?.property_id ?? `MY-${Date.now().toString(36).toUpperCase()}`;
    const body = {
      property_id: id,
      property_type: f.property_type,
      year_built: num(f.year_built),
      floor_area_m2: num(f.floor_area_m2),
      bedrooms: num(f.bedrooms),
      region: f.region,
      postcode_district: f.postcode_district.trim().toUpperCase() || null,
      energy_rating: { band: f.band || null, sap_score: num(f.sap) },
      heating: { system: f.heating, fuel: FUEL_OF[f.heating], boiler_age_years: num(f.boiler_age) },
      insulation: { roof_type: f.roof_type, loft_mm: f.roof_type === "pitched" ? num(f.loft_mm) : null, wall_type: f.wall_type },
      glazing: { type: f.glazing, glazed_proportion_pct: num(f.glazed_pct) },
      renewables: { solar_pv_kwp: num(f.pv_kwp) ?? 0, solar_thermal: f.solar_thermal },
      smart_controls: f.controls,
      current_value: f.value ? { estimate_gbp: num(f.value), source: "owner estimate" } : {},
      constraints: { listed_building: f.listed, conservation_area: f.conservation, outdoor_space_for_heat_pump: f.outdoor, roof_orientation: f.orientation },
      // blank months are left out entirely: missing is never treated as zero
      energy_usage: months
        .map((m, i) => ({ month: m, electricity_kwh: num(elec[i]), gas_kwh: num(gas[i]) }))
        .filter((r) => r.electricity_kwh != null || r.gas_kwh != null),
      data_label: "entered by the customer",
    };
    try {
      await engine<Report>(`assess?save=true&label=${encodeURIComponent(f.label)}`, { method: "POST", body });
      router.push("/my-home");
    } catch (e2) {
      setErr((e2 as Error).message);
      setBusy(false);
    }
  }

  const sel = (k: keyof typeof f, opts: Opt[]) => (
    <select className="select" value={String(f[k])} onChange={set(k)}>
      {opts.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
    </select>
  );

  return (
    <form onSubmit={submit} className="grid" style={{ gap: "1.25rem" }}>
      <section className="card">
        <div className="card-h">
          <h2>{existing ? "Your home" : "About the home"}</h2>
          <button type="button" className="btn ghost sm" onClick={example}>Fill with an example</button>
        </div>
        <div className="form-grid">
          <label className="field"><span>Name for this home</span><input className="input" value={f.label} onChange={set("label")} required /></label>
          <label className="field"><span>Property type</span>{sel("property_type", PTYPES)}</label>
          <label className="field"><span>Year built</span><input className="input" type="number" min={1700} max={2030} value={f.year_built} onChange={set("year_built")} /></label>
          <label className="field"><span>Floor area (m²)</span><input className="input" type="number" min={10} max={1000} value={f.floor_area_m2} onChange={set("floor_area_m2")} /></label>
          <label className="field"><span>Bedrooms</span><input className="input" type="number" min={0} max={12} value={f.bedrooms} onChange={set("bedrooms")} /></label>
          <label className="field"><span>Region</span>{sel("region", REGIONS.map((r) => [r, r]))}</label>
          <label className="field"><span>Postcode district (e.g. LS8)</span><input className="input" value={f.postcode_district} onChange={set("postcode_district")} placeholder="optional, improves the value model" /></label>
          <label className="field"><span>Current value estimate (£)</span><input className="input" type="number" min={0} value={f.value} onChange={set("value")} placeholder="optional" /></label>
        </div>
      </section>

      <section className="card">
        <div className="card-h"><h2>Energy rating and features</h2><span className="small">Leave “Not sure” if you don&apos;t know: we estimate it and say so.</span></div>
        <div className="form-grid">
          <label className="field"><span>EPC band</span>
            <select className="select" value={f.band} onChange={set("band")}>
              <option value="">Don&apos;t know (estimate it)</option>
              {"ABCDEFG".split("").map((b) => <option key={b} value={b}>{b}</option>)}
            </select>
          </label>
          <label className="field"><span>SAP points (if on the certificate)</span><input className="input" type="number" min={1} max={120} value={f.sap} onChange={set("sap")} /></label>
          <label className="field"><span>Heating</span>{sel("heating", HEATING)}</label>
          <label className="field"><span>Heating controls</span>{sel("controls", CONTROLS)}</label>
          <label className="field"><span>Roof</span>{sel("roof_type", ROOF)}</label>
          {f.roof_type === "pitched" && (
            <label className="field"><span>Loft insulation depth (mm)</span><input className="input" type="number" min={0} max={600} value={f.loft_mm} onChange={set("loft_mm")} /></label>
          )}
          <label className="field"><span>Walls</span>{sel("wall_type", WALLS)}</label>
          <label className="field"><span>Glazing</span>{sel("glazing", GLAZING)}</label>
          <label className="field"><span>Share of windows multi-glazed (%)</span><input className="input" type="number" min={0} max={100} value={f.glazed_pct} onChange={set("glazed_pct")} /></label>
          <label className="field"><span>Solar PV size (kWp)</span><input className="input" type="number" min={0} step={0.1} value={f.pv_kwp} onChange={set("pv_kwp")} /></label>
          <label className="field"><span>Roof orientation</span>{sel("orientation", [["south", "South"], ["east_west", "East/West"], ["north", "North"], ["unknown", "Not sure"]])}</label>
        </div>
        <div style={{ display: "flex", flexWrap: "wrap", gap: "1.25rem", marginTop: "1rem" }}>
          <label className="checkrow"><input type="checkbox" checked={f.solar_thermal} onChange={set("solar_thermal")} /> Solar water heating</label>
          <label className="checkrow"><input type="checkbox" checked={f.outdoor} onChange={set("outdoor")} /> Outdoor space for a heat pump</label>
          <label className="checkrow"><input type="checkbox" checked={f.listed} onChange={set("listed")} /> Listed building</label>
          <label className="checkrow"><input type="checkbox" checked={f.conservation} onChange={set("conservation")} /> Conservation area</label>
        </div>
      </section>

      <section className="card">
        <div className="card-h">
          <h2>Meter readings (kWh per month)</h2>
          <span className="small">Optional. Leave a month blank if you don&apos;t have it: we never count a missing month as zero. With fewer than 9 months we use typical use for similar homes and label it.</span>
        </div>
        <div className="table-wrap" style={{ boxShadow: "none" }}>
          <table className="table compact">
            <thead><tr><th>Month</th>{months.map((m) => <th key={m} className="num">{m.slice(2)}</th>)}</tr></thead>
            <tbody>
              {([["Electricity", elec, setElec], ["Gas", gas, setGas]] as const).map(([label, vals, setter]) => (
                <tr key={label}>
                  <td><b>{label}</b></td>
                  {months.map((m, i) => (
                    <td key={m} style={{ padding: ".3rem" }}>
                      <input className="input" style={{ minWidth: "4.2rem", padding: ".35rem .4rem" }} inputMode="decimal" value={vals[i]}
                        aria-label={`${label} ${m}`}
                        onChange={(e) => { const n = [...vals]; n[i] = e.target.value.replace(/[^0-9.]/g, ""); setter(n); }} />
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {err && <p className="alert err">{err}</p>}
      <div><button className="btn" disabled={busy}>{busy ? "Saving…" : existing ? "Save changes" : "Calculate my Green Home Score"}</button></div>
    </form>
  );
}
