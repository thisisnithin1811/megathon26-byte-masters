"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { engine, MEMORY_DEPENDENTS, notifyChanged, useEngine } from "@/lib/api";
import { useVoiceCall } from "./use-voice-call";
import type { MyHomeListItem } from "@/lib/types";
import { compactNumber, WrappedTick, WrappedTickY } from "@/components/report/chart-ticks";

type Table = { title: string; columns: string[]; rows: unknown[][] };
type Series = { key: string; label: string; color: string };
type Chart = {
  id: string;
  type: "bar" | "hbar" | "line";
  title: string;
  x: string;
  series: Series[];
  data: Record<string, string | number | null>[];
  unit?: string;
  stacked?: boolean;
  note?: string | null;
};
type ChatResponse = {
  reply: string;
  tables: Table[];
  charts?: Chart[];
  tools_used: string[];
  model?: string | null;
  guard: { in_scope?: boolean | null; grounded_pct?: number; numbers_verified?: number; numbers_found?: number };
};
type Msg = { role: "user" | "assistant"; text: string; meta?: Omit<ChatResponse, "reply">; voice?: boolean };

const SUGGESTIONS = [
  "Why is my score what it is?",
  "What should I do first, and why?",
  "What if I only add solar panels?",
  "Show my energy use as a chart",
  "Show my saved reports as a table",
  "What have I told you so far?",
];

const TOOL_LABEL: Record<string, string> = {
  get_home_report: "home report",
  run_whatif: "what-if re-run",
  list_my_homes: "my homes",
  query_my_records: "your records",
  show_chart: "chart",
  remember: "saved to memory",
};

function fmtValue(v: unknown, unit?: string): string {
  if (typeof v !== "number") return "–";
  const n = v.toLocaleString("en-GB", { maximumFractionDigits: 2 });
  if (unit === "£") return `£${n}`;
  if (unit === "/100") return `${n}/100`;
  return unit ? `${n} ${unit}` : n;
}

function axisValue(v: number, unit?: string): string {
  const abs = Math.abs(v);
  const n = abs >= 1_000_000 ? `${+(v / 1_000_000).toFixed(1)}m` : abs >= 10_000 ? `${Math.round(v / 1000)}k` : v.toLocaleString("en-GB");
  return unit === "£" ? `£${n}` : n;
}

const AXIS_TICK = { fontSize: 10, fill: "var(--muted)" };
const TOOLTIP_STYLE = { background: "var(--surface)", border: "1px solid var(--line)", borderRadius: 10, fontSize: 12 };

// Charts come from the engines' numbers (server-built specs), never from the model's text.
function ChatChart({ c }: { c: Chart }) {
  const horizontal = c.type === "hbar";
  const height = horizontal ? Math.max(160, 34 * c.data.length + 50) : 250;
  const hasNegative = c.data.some((d) => c.series.some((s) => typeof d[s.key] === "number" && (d[s.key] as number) < 0));
  const legend = c.series.length > 1 ? <Legend wrapperStyle={{ fontSize: 11 }} /> : null;
  const tooltip = <Tooltip formatter={(v) => fmtValue(v, c.unit)} contentStyle={TOOLTIP_STYLE} cursor={{ fill: "var(--spruce-soft)", opacity: 0.4 }} />;
  const grid = <CartesianGrid strokeDasharray="2 4" stroke="var(--line)" vertical={horizontal} horizontal={!horizontal} />;
  return (
    <figure className="chat-chart">
      <figcaption>{c.title}{c.unit && c.unit !== "/100" && c.unit !== "£" ? ` (${c.unit})` : ""}</figcaption>
      <div style={{ height }}>
        <ResponsiveContainer width="100%" height="100%">
          {c.type === "line" ? (
            <LineChart data={c.data} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
              {grid}
              <XAxis dataKey={c.x} tick={<WrappedTick maxChars={10} />} height={46} tickLine={false} />
              <YAxis tick={AXIS_TICK} width={44} tickFormatter={compactNumber} domain={c.unit === "/100" ? [0, 100] : ["auto", "auto"]} />
              {tooltip}
              {legend}
              {c.series.map((s) => (
                <Line key={s.key} type="monotone" dataKey={s.key} name={s.label} stroke={s.color} strokeWidth={2}
                  dot={{ r: 3 }} connectNulls />
              ))}
            </LineChart>
          ) : (
            <BarChart data={c.data} layout={horizontal ? "vertical" : "horizontal"} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
              {grid}
              {horizontal ? (
                <>
                  <XAxis type="number" tick={AXIS_TICK} tickFormatter={(v) => axisValue(v, c.unit)} />
                  <YAxis type="category" dataKey={c.x} tick={<WrappedTickY />} width={104} interval={0} tickLine={false} />
                </>
              ) : (
                <>
                  <XAxis dataKey={c.x} tick={<WrappedTick maxChars={10} />} interval={0} height={46} tickLine={false} />
                  <YAxis tick={AXIS_TICK} width={52} tickFormatter={(v) => axisValue(v, c.unit)}
                    domain={c.unit === "/100" ? [0, 100] : c.unit === "£" ? [(min: number) => Math.floor(min * 0.97), "auto"] : [hasNegative ? "auto" : 0, "auto"]} />
                </>
              )}
              {tooltip}
              {legend}
              {hasNegative && (horizontal ? <ReferenceLine x={0} stroke="var(--muted)" /> : <ReferenceLine y={0} stroke="var(--muted)" />)}
              {c.series.map((s, i) => (
                <Bar key={s.key} dataKey={s.key} name={s.label} fill={s.color} stackId={c.stacked ? "s" : undefined}
                  radius={c.stacked && i < c.series.length - 1 ? 0 : horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0]} maxBarSize={36} />
              ))}
            </BarChart>
          )}
        </ResponsiveContainer>
      </div>
      {c.note && <p className="small">{c.note}</p>}
    </figure>
  );
}

function cell(v: unknown): string {
  if (v == null || v === "") return "–";
  if (typeof v === "number") return Number.isInteger(v) ? v.toLocaleString("en-GB") : v.toLocaleString("en-GB", { maximumFractionDigits: 2 });
  if (typeof v === "boolean") return v ? "yes" : "no";
  return String(v);
}

// Plain text with short bullet or numbered lists; markdown emphasis, headings and table rules are stripped.
type Block = { kind: "p" | "ul" | "ol"; lines: string[] };
function Text({ text }: { text: string }) {
  const blocks: Block[] = [];
  for (const raw of text.replace(/\*\*|__|`/g, "").split("\n")) {
    const line = raw.trim().replace(/^#{1,6}\s+/, "");
    if (!line || /^\|?[\s:|-]+\|?$/.test(line)) continue;
    const kind: Block["kind"] = /^[-*•]\s+/.test(line) ? "ul" : /^\d+[.)]\s+/.test(line) ? "ol" : "p";
    const body = line.replace(/^([-*•]|\d+[.)])\s+/, "");
    const last = blocks[blocks.length - 1];
    if (kind !== "p" && last?.kind === kind) last.lines.push(body);
    else blocks.push({ kind, lines: [body] });
  }
  return (
    <>
      {blocks.map((b, i) =>
        b.kind === "ul" ? (
          <ul key={i}>{b.lines.map((l, j) => <li key={j}>{l}</li>)}</ul>
        ) : b.kind === "ol" ? (
          <ol key={i}>{b.lines.map((l, j) => <li key={j}>{l}</li>)}</ol>
        ) : (
          <p key={i}>{b.lines[0]}</p>
        ),
      )}
    </>
  );
}

function DataTable({ t }: { t: Table }) {
  return (
    <figure className="chat-table">
      <figcaption>{t.title}</figcaption>
      {t.rows.length === 0 ? (
        <p className="small">No rows.</p>
      ) : (
        <div className="chat-table-scroll">
          <table>
            <thead><tr>{t.columns.map((c) => <th key={c}>{c}</th>)}</tr></thead>
            <tbody>
              {t.rows.map((r, i) => (
                <tr key={i}>{r.map((v, j) => <td key={j}>{cell(v)}</td>)}</tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </figure>
  );
}

function Avatar() {
  return (
    <span className="chat-avatar" aria-hidden="true">
      <svg viewBox="0 0 24 24" width="16" height="16">
        <path d="M4.5 11.5 12 5.5l7.5 6V19a1 1 0 0 1-1 1h-4v-4.5h-5V20h-4a1 1 0 0 1-1-1z" fill="currentColor" />
      </svg>
    </span>
  );
}

export function ChatWidget() {
  const [open, setOpen] = useState(false);
  const [msgs, setMsgs] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // the assistant only ever talks about the customer's ONE home, whatever page is open
  const myHome = useEngine<MyHomeListItem[]>("me/homes");
  const mine = myHome.data?.[0] ?? null;
  const home = mine?.property_id ?? null;
  const endRef = useRef<HTMLDivElement>(null);
  const inputRef = useRef<HTMLTextAreaElement>(null);
  // Voice transcripts arrive phrase by phrase: keep appending to the speaker's current turn, so each side
  // of the conversation reads as one message until the other side speaks.
  const onTranscript = useCallback((role: "user" | "assistant", text: string) => {
    setMsgs((m) => {
      const last = m[m.length - 1];
      if (last && last.voice && last.role === role) {
        return [...m.slice(0, -1), { ...last, text: `${last.text} ${text}`.replace(/\s+/g, " ").trim() }];
      }
      return [...m, { role, text: text.trim(), voice: true }];
    });
  }, []);
  const voice = useVoiceCall(onTranscript);
  const live = voice.status !== "idle";

  useEffect(() => {
    endRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [msgs, busy]);

  useEffect(() => {
    if (!open) return;
    inputRef.current?.focus();
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  async function send(text: string) {
    const message = text.trim();
    if (!message || busy) return;
    const history = msgs.map(({ role, text: t }) => ({ role, text: t }));
    setMsgs((m) => [...m, { role: "user", text: message }]);
    setInput("");
    setBusy(true);
    setError(null);
    try {
      const r = await engine<ChatResponse>("chat", { method: "POST", body: { message, history, property_id: home } });
      const { reply, ...meta } = r;
      setMsgs((m) => [...m, { role: "assistant", text: reply, meta }]);
      // a saved preference changes the memory timeline and which upgrades are recommended: refresh those views now
      if (r.tools_used?.includes("remember")) notifyChanged(MEMORY_DEPENDENTS);
    } catch (e) {
      setError((e as Error).message);
      // the engine may have finished (and saved a preference) after the connection dropped: refresh anyway
      notifyChanged(MEMORY_DEPENDENTS);
    } finally {
      setBusy(false);
    }
  }

  function grow(el: HTMLTextAreaElement) {
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 140)}px`;
  }

  return (
    <>
      {open && (
        <section className="chat-panel" role="dialog" aria-label="Green Home assistant" aria-modal="false">
          <header className="chat-head">
            <Avatar />
            <div className="chat-head-text">
              <strong>Green Home assistant</strong>
              <span className="small">{mine ? `About your home: ${mine.label}` : myHome.data ? "Add your home to get personal answers" : "Loading your home…"}</span>
            </div>
            <div className="chat-head-actions">
              {msgs.length > 0 && (
                <button className="icon-btn" aria-label="Clear conversation" title="Clear conversation"
                  onClick={() => { setMsgs([]); setError(null); }} disabled={busy || live}>
                  <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
                    <path d="M4 7h16M9 7V4h6v3M6.5 7l1 13h9l1-13" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
                  </svg>
                </button>
              )}
              <button className="icon-btn" aria-label="Close chat" title="Close" onClick={() => { voice.stop(); setOpen(false); }}>
                <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
                  <path d="M6 6l12 12M18 6 6 18" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
                </svg>
              </button>
            </div>
          </header>

          {live && (
            <div className={`voice-bar ${voice.status}`} role="status">
              <span className="voice-dot" />
              <span className="voice-bar-text">{voice.status === "connecting" ? "Connecting…" : "You're on a voice call"}</span>
              <span className="voice-level" aria-hidden="true">
                {[0.15, 0.35, 0.55, 0.75, 0.9].map((t) => <i key={t} className={voice.volume > t ? "on" : ""} />)}
              </span>
              <button className="btn sm clay" onClick={voice.stop}>End</button>
            </div>
          )}
          {voice.note && live && <p className="voice-note small">{voice.note}</p>}

          <div className="chat-body">
            {msgs.length === 0 && (
              <div className="chat-empty">
                <div className="chat-msg assistant">
                  <Avatar />
                  <div className="chat-bubble">
                    <p>Hi! Ask me anything about <b>your</b> home: its score, what to improve, savings, carbon or value. You can type, or tap the microphone to talk.</p>
                  </div>
                </div>
                <div className="suggest">
                  {SUGGESTIONS.map((s) => (
                    <button key={s} type="button" onClick={() => send(s)} disabled={busy || live}>{s}</button>
                  ))}
                </div>
              </div>
            )}
            {msgs.map((m, i) => (
              <div key={i} className={`chat-msg ${m.role}`}>
                {m.role === "assistant" && <Avatar />}
                <div className="chat-col">
                  <div className="chat-bubble">
                    <Text text={m.text} />
                    {m.meta?.charts?.map((c, j) => <ChatChart key={`c${j}`} c={c} />)}
                    {m.meta?.tables?.map((t, j) => <DataTable key={j} t={t} />)}
                  </div>
                  {(m.voice || (m.role === "assistant" && m.meta)) && (
                    <div className="chat-meta">
                      {m.voice && <span className="voice-tag">Spoken</span>}
                      {m.meta?.guard?.in_scope === false && <span className="badge warn">outside this app</span>}
                      {m.meta?.tools_used?.map((t, j) => <span key={j} className="badge">{TOOL_LABEL[t] ?? t}</span>)}
                      {m.meta?.guard?.numbers_found ? (
                        <span className={`badge ${m.meta.guard.grounded_pct === 100 ? "ok" : "warn"}`}>
                          {m.meta.guard.numbers_verified}/{m.meta.guard.numbers_found} numbers verified
                        </span>
                      ) : null}
                    </div>
                  )}
                </div>
              </div>
            ))}
            {busy && (
              <div className="chat-msg assistant">
                <Avatar />
                <div className="chat-bubble chat-typing" aria-label="Thinking"><span /><span /><span /></div>
              </div>
            )}
            {error && <p className="alert err">{error}</p>}
            {voice.error && <p className="alert err">Voice: {voice.error}</p>}
            <div ref={endRef} />
          </div>

          <form className="composer" onSubmit={(e) => { e.preventDefault(); send(input); }}>
            <div className={`composer-box ${live ? "disabled" : ""}`}>
              <textarea
                ref={inputRef}
                rows={1}
                value={input}
                placeholder={live ? "Voice call in progress…" : "Ask about your home…"}
                maxLength={1500}
                disabled={live}
                aria-label="Message"
                onChange={(e) => { setInput(e.target.value); grow(e.target); }}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    send(input);
                    e.currentTarget.style.height = "auto";
                  }
                }}
              />
              {voice.available && (
                <button type="button" className={`composer-btn mic ${live ? "live" : ""}`}
                  aria-label={live ? "End voice call" : "Talk to the assistant"} aria-pressed={live}
                  title={live ? "End voice call" : "Talk to the assistant"}
                  onClick={() => (live ? voice.stop() : voice.start(home))}>
                  <svg viewBox="0 0 24 24" width="19" height="19" aria-hidden="true">
                    <rect x="9" y="3" width="6" height="11" rx="3" fill="none" stroke="currentColor" strokeWidth="2" />
                    <path d="M5 11a7 7 0 0 0 14 0M12 18v3M8.5 21h7" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
                  </svg>
                </button>
              )}
              <button className="composer-btn send" aria-label="Send" title="Send" disabled={busy || live || !input.trim()}>
                <svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true">
                  <path d="M4 12 20 4l-6 16-3-7z" fill="currentColor" />
                </svg>
              </button>
            </div>
            <p className="composer-hint">Enter to send, Shift+Enter for a new line{voice.available ? ", or use the microphone to talk" : ""}</p>
          </form>
        </section>
      )}
      <button className="chat-fab" aria-expanded={open} aria-label={open ? "Close chat" : "Chat with me"} onClick={() => setOpen((o) => !o)}>
        <svg viewBox="0 0 24 24" width="20" height="20" aria-hidden="true">
          <path d="M4 5h16v10H8l-4 4z" fill="none" stroke="currentColor" strokeWidth="2" strokeLinejoin="round" />
        </svg>
        <span className="chat-fab-label">{open ? "Close" : "Chat with Me"}</span>
      </button>
    </>
  );
}
