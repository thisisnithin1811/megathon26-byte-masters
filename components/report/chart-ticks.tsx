"use client";

// Shared axis helpers so category labels never overlap: compact names, wrapped onto short lines.
const SHORT: Record<string, string> = {
  "Cavity wall insulation": "Cavity wall",
  "Solid wall insulation (internal or external)": "Solid wall",
  "Solid wall insulation": "Solid wall",
  "Roof or loft insulation (to 270 mm)": "Loft",
  "Roof or loft insulation": "Loft",
  "Loft insulation": "Loft",
  "Double glazing": "Glazing",
  "Heating controls upgrade (smart thermostat, room thermostat and TRVs)": "Controls",
  "Heating controls upgrade": "Controls",
  "Smart thermostat": "Controls",
  "Air source heat pump": "Heat pump",
  "Solar panels (PV)": "Solar",
  "Solar panels": "Solar",
  "Solar pv": "Solar",
};

export function shortLabel(label: unknown): string {
  const s = String(label ?? "");
  return SHORT[s] ?? SHORT[s.split(" (")[0]] ?? s.split(" (")[0];
}

export function compactNumber(v: number): string {
  const a = Math.abs(v);
  const sign = v < 0 ? "−" : "";
  if (a >= 1_000_000) return `${sign}${+(a / 1_000_000).toFixed(1)}m`;
  if (a >= 1_000) return `${sign}${+(a / 1_000).toFixed(a >= 10_000 ? 0 : 1)}k`;
  return `${sign}${+a.toFixed(a < 10 ? 2 : 0)}`;
}

function lines(text: string, max: number, maxLines = 3): string[] {
  const out: string[] = [];
  let cur = "";
  for (const w of text.split(/\s+/)) {
    if (!cur) cur = w;
    else if ((cur + " " + w).length <= max) cur += " " + w;
    else {
      out.push(cur);
      cur = w;
    }
  }
  if (cur) out.push(cur);
  if (out.length > maxLines) {
    out.length = maxLines;
    out[maxLines - 1] = out[maxLines - 1].slice(0, Math.max(1, max - 1)) + "…";
  }
  return out;
}

type TickProps = { x?: number; y?: number; payload?: { value?: unknown }; maxChars?: number };

// Category labels under bars / points: short names wrapped onto up to three lines, centred.
export function WrappedTick({ x = 0, y = 0, payload, maxChars = 11 }: TickProps) {
  const parts = lines(shortLabel(payload?.value), maxChars);
  return (
    <g transform={`translate(${x},${y})`}>
      <text textAnchor="middle" fontSize={10.5} fill="var(--muted)">
        {parts.map((l, i) => (
          <tspan key={i} x={0} dy={i === 0 ? 12 : 12}>{l}</tspan>
        ))}
      </text>
    </g>
  );
}

// Category labels beside horizontal bars: right-aligned, wrapped, vertically centred on the bar.
export function WrappedTickY({ x = 0, y = 0, payload, maxChars = 16 }: TickProps) {
  const parts = lines(shortLabel(payload?.value), maxChars, 2);
  const start = -((parts.length - 1) * 12) / 2 + 4;
  return (
    <g transform={`translate(${x},${y})`}>
      <text textAnchor="end" fontSize={10.5} fill="var(--muted)">
        {parts.map((l, i) => (
          <tspan key={i} x={-4} dy={i === 0 ? start : 12}>{l}</tspan>
        ))}
      </text>
    </g>
  );
}
