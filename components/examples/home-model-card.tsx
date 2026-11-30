"use client";

import dynamic from "next/dynamic";
import { fmt, useEngine } from "@/lib/api";

const HomeModel3D = dynamic(() => import("./home-model-3d"), {
  ssr: false,
  loading: () => <div className="skeleton" style={{ height: "100%" }} />,
});

const TYPE_LABEL: Record<string, string> = {
  detached: "Detached house",
  semi_detached: "Semi-detached house",
  terraced: "Mid-terrace house",
  flat: "Flat in a low-rise block",
  bungalow: "Bungalow",
};

type Prop = {
  property_type?: string | null;
  year_built?: number | string | null;
  floor_area_m2?: number | null;
  insulation?: { wall_type?: string | null; roof_type?: string | null; loft_mm?: number | null } | null;
  glazing?: { type?: string | null } | null;
  heating?: { system?: string | null } | null;
  renewables?: { solar_pv_kwp?: number | null } | null;
  data_label?: string | null;
};

// The example home in 3D, shaped by its EPC property type (one house model, re-assembled per type).
export function HomeModelCard({ pid }: { pid: string }) {
  const p = useEngine<Prop>(`properties/${encodeURIComponent(pid)}`).data;
  const type = p?.property_type ?? null;
  const ins = p?.insulation ?? {};
  const facts = p
    ? [
        p.year_built && `Built ${p.year_built}`,
        p.floor_area_m2 && `${p.floor_area_m2} m²`,
        ins.wall_type && ins.wall_type !== "unknown" && `${fmt.title(ins.wall_type)} walls`,
        p.glazing?.type && p.glazing.type !== "unknown" && `${fmt.title(p.glazing.type)} glazing`,
        p.heating?.system && fmt.title(p.heating.system),
        type === "flat" && ins.roof_type && (ins.roof_type === "dwelling_above" ? "Dwelling above" : "Top floor"),
        (p.renewables?.solar_pv_kwp ?? 0) > 0 && `${p.renewables!.solar_pv_kwp} kWp solar`,
      ].filter(Boolean) as string[]
    : [];
  return (
    <section className="card home3d-card" aria-labelledby="home3d-h">
      <div className="card-h">
        <div>
          <span className="eyebrow">Home in 3D</span>
          <h2 id="home3d-h" style={{ fontSize: "1.25rem", marginTop: ".2rem" }}>{type ? TYPE_LABEL[type] ?? fmt.title(type) : "Loading…"}</h2>
        </div>
        <span className="small home3d-hint">Drag to rotate, scroll to zoom</span>
      </div>
      <div className="home3d-stage">
        {p && (
          <HomeModel3D
            key={pid}
            propertyType={type}
            yearBuilt={p.year_built}
            roofType={ins.roof_type}
            glazing={p.glazing?.type}
            solar={(p.renewables?.solar_pv_kwp ?? 0) > 0}
            heatPump={p.heating?.system === "heat_pump"}
          />
        )}
      </div>
      {facts.length > 0 && <ul className="facts home3d-facts">{facts.map((f) => <li key={f}>{f}</li>)}</ul>}
    </section>
  );
}
