"use client";

import { useCallback, useEffect, useState } from "react";

// All calls go through the Next.js route handler (app/api/engine), which adds the Clerk identity.
export async function engine<T>(path: string, init?: { method?: string; body?: unknown }): Promise<T> {
  const res = await fetch(`/api/engine/${path}`, {
    method: init?.method ?? "GET",
    headers: { "content-type": "application/json" },
    body: init?.body === undefined ? undefined : JSON.stringify(init.body),
    cache: "no-store",
  });
  const text = await res.text();
  let data: unknown = null;
  try {
    data = text ? JSON.parse(text) : null;
  } catch {
    data = { detail: text };
  }
  if (!res.ok) {
    const detail = (data as { detail?: unknown })?.detail;
    throw new Error(typeof detail === "string" ? detail : `Request failed (${res.status})`);
  }
  return data as T;
}

// Live refresh: after something changes server-side data (e.g. the assistant saves a preference to memory),
// call notifyChanged with the path prefixes affected. Every mounted useEngine whose path starts with one of
// them refetches, in this tab and in other open tabs of the app.
const CHANGED = "engine:changed";
let channel: BroadcastChannel | null = null;
function bus(): BroadcastChannel | null {
  if (typeof window === "undefined" || typeof BroadcastChannel === "undefined") return null;
  return (channel ??= new BroadcastChannel(CHANGED));
}

export function notifyChanged(prefixes: string[]) {
  if (typeof window === "undefined" || !prefixes.length) return;
  window.dispatchEvent(new CustomEvent<string[]>(CHANGED, { detail: prefixes }));
  try {
    bus()?.postMessage(prefixes);
  } catch {
    /* other tabs simply refresh on their next load */
  }
}

// What customer memory affects: the memory timeline, the report history, and every report or My home view
// (rejected upgrades and constraints change which upgrades are recommended).
export const MEMORY_DEPENDENTS = ["me/memory", "me/history", "me/homes", "me/leaderboard", "properties", "whatif/suggestions"];

// Keyed fetch: state is only set from the async callbacks, and `loading` is derived by comparing the
// key of the last settled request with the current one, so no state is set synchronously in the effect.
export function useEngine<T>(path: string | null) {
  const [nonce, setNonce] = useState(0);
  const key = path ? `${path}#${nonce}` : null;
  const [state, setState] = useState<{ key: string | null; data: T | null; error: string | null }>({
    key: null,
    data: null,
    error: null,
  });

  useEffect(() => {
    if (!path || !key) return;
    let live = true;
    engine<T>(path)
      .then((data) => live && setState({ key, data, error: null }))
      .catch((e: Error) => live && setState((s) => ({ key, data: s.data, error: e.message })));
    return () => {
      live = false;
    };
  }, [path, key]);

  useEffect(() => {
    if (!path) return;
    const hit = (prefixes: unknown) =>
      Array.isArray(prefixes) && prefixes.some((p) => typeof p === "string" && path.startsWith(p)) && setNonce((n) => n + 1);
    const onLocal = (e: Event) => hit((e as CustomEvent<string[]>).detail);
    const onOther = (e: MessageEvent) => hit(e.data);
    window.addEventListener(CHANGED, onLocal);
    const b = bus();
    b?.addEventListener("message", onOther);
    return () => {
      window.removeEventListener(CHANGED, onLocal);
      b?.removeEventListener("message", onOther);
    };
  }, [path]);

  const reload = useCallback(() => setNonce((n) => n + 1), []);
  const setData = useCallback((data: T) => setState((s) => ({ ...s, data })), []);
  const settled = state.key === key;
  return {
    data: state.data,
    error: settled ? state.error : null,
    loading: Boolean(key) && !settled,
    fresh: settled,
    reload,
    setData,
  };
}

export const fmt = {
  kwh: (v: number | null | undefined) => (v == null ? "–" : `${Math.round(v).toLocaleString("en-GB")} kWh`),
  num: (v: number | null | undefined, d = 0) =>
    v == null ? "–" : v.toLocaleString("en-GB", { minimumFractionDigits: d, maximumFractionDigits: d }),
  gbp: (v: number | null | undefined) => (v == null ? "–" : `£${Math.round(v).toLocaleString("en-GB")}`),
  pct: (v: number | null | undefined, d = 1) => (v == null ? "–" : `${v.toFixed(d)}%`),
  cost: (c: { low?: number; high?: number; median?: number } | null | undefined) =>
    !c ? "–" : c.low != null && c.high != null
      ? `£${Math.round(c.low).toLocaleString("en-GB")}–£${Math.round(c.high).toLocaleString("en-GB")}`
      : c.median != null ? `about £${Math.round(c.median).toLocaleString("en-GB")} (median)` : "–",
  title: (s: string | null | undefined) => (s ? s.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase()) : "–"),
};

export const CLASS_COLOR: Record<string, string> = {
  "Highly efficient": "var(--r1)",
  Good: "var(--r2)",
  Moderate: "var(--r3)",
  Poor: "var(--r4)",
  "Very poor": "var(--r5)",
};

export const BAND_COLOR: Record<string, string> = {
  A: "var(--epc-a)",
  B: "var(--epc-b)",
  C: "var(--epc-c)",
  D: "var(--epc-d)",
  E: "var(--epc-e)",
  F: "var(--epc-f)",
  G: "var(--epc-g)",
};
