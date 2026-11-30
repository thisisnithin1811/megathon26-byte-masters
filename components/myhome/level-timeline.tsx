"use client";

import type { GameScore } from "@/lib/types";

// One small drawn icon per level, growing from a seedling to a forest.
export function LevelIcon({ name, size = 22 }: { name: string; size?: number }) {
  const stroke = { fill: "none", stroke: "currentColor", strokeWidth: 1.8, strokeLinecap: "round" as const, strokeLinejoin: "round" as const };
  return (
    <svg viewBox="0 0 24 24" width={size} height={size} aria-hidden="true">
      {name === "Seedling" && (
        <>
          <path d="M12 20v-6" {...stroke} />
          <path d="M12 14c-3 0-4.5-1.6-4.5-4 2.6 0 4.5 1.4 4.5 4zM12 14c2.6 0 4-1.4 4-3.6-2.3 0-4 1.2-4 3.6z" fill="currentColor" />
          <path d="M8 20h8" {...stroke} />
        </>
      )}
      {name === "Sprout" && (
        <>
          <path d="M12 20V9" {...stroke} />
          <path d="M12 12c-3.6 0-5.5-2-5.5-5 3.2 0 5.5 1.8 5.5 5zM12 10c3.2 0 5-1.8 5-4.6-2.9 0-5 1.6-5 4.6zM12 15c2.4 0 3.8-1.3 3.8-3.3-2.1 0-3.8 1.1-3.8 3.3z" fill="currentColor" />
          <path d="M8 20h8" {...stroke} />
        </>
      )}
      {name === "Sapling" && (
        <>
          <path d="M12 21v-8M12 16l-2.5-2" {...stroke} />
          <ellipse cx="12" cy="9" rx="4.5" ry="5.5" fill="currentColor" />
        </>
      )}
      {name === "Oak" && (
        <>
          <path d="M12 21v-6M12 17l-3-2.5M12 18l3-2.5" {...stroke} />
          <path d="M5 11.5C5 8 7.5 5 11 5c1-1.4 2.8-2 4.4-1.2 2.6.4 4.6 2.8 4.6 5.7 0 3.6-3 5.5-6.5 5.5h-4C7.6 15 5 14 5 11.5z" fill="currentColor" />
        </>
      )}
      {name === "Forest" && (
        <>
          <path d="M7 21v-3M17 21v-3M12 21v-4" {...stroke} />
          <path d="M7 4l3.5 7H9l3 5H2l3-5H3.5zM17 4l3.5 7H19l3 5H12l3-5h-1.5z" fill="currentColor" opacity="0.75" />
          <path d="M12 3l4 8h-1.8l3.3 6H6.5L9.8 11H8z" fill="currentColor" />
        </>
      )}
    </svg>
  );
}

export function LevelTimeline({ g }: { g: GameScore }) {
  const levels = g.level.levels ?? [];
  if (!levels.length) return null;
  const idx = Math.max(0, levels.findIndex((l) => l.name === g.level.name));
  const last = levels.length - 1;
  const step = 100 / last;
  const pos = idx >= last ? 100 : (idx + g.level.progress_pct / 100) * step; // where you stand on the bar
  const togo = g.level.next_at != null ? g.level.next_at - g.points : 0;

  return (
    <div className="lvl" role="img"
      aria-label={`${g.level.name}, ${g.points} points${g.level.next_name ? `, ${togo} points to ${g.level.next_name}` : ", top level"}`}>
      <div className="lvl-track">
        {levels.slice(0, last).map((l, i) => {
          const fill = i < idx ? 100 : i === idx ? (idx >= last ? 100 : g.level.progress_pct) : 0;
          return (
            <div key={l.name} className={`lvl-seg ${i < idx ? "done" : i === idx ? "current" : ""} ${i === 0 ? "first" : ""} ${i === last - 1 ? "last" : ""}`}
              style={{ left: `${i * step}%`, width: `${step}%` }}>
              <i style={{ width: `${fill}%` }} />
            </div>
          );
        })}
        {levels.map((l, i) => (
          <div key={l.name} className={`lvl-node ${i <= idx ? "reached" : ""} ${i === idx + 1 ? "next" : ""}`} style={{ left: `${i * step}%` }}>
            <span className="lvl-dot"><LevelIcon name={l.name} size={18} /></span>
            <span className="lvl-name">{l.name}</span>
            <span className="lvl-at">{l.at}</span>
          </div>
        ))}
        {g.points > 0 && idx < last && <span className="lvl-pin" style={{ left: `${pos}%` }} aria-hidden="true" />}
      </div>
    </div>
  );
}
