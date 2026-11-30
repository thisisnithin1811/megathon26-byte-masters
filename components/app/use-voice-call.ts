"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { engine, MEMORY_DEPENDENTS, notifyChanged } from "@/lib/api";

// Voice conversation with Vapi. The engine builds the assistant (same context and rules as the text chat);
// the browser only holds the PUBLIC key. If Vapi rejects the primary model before the call starts, the
// call is retried once with the fallback model from the same config.
export const VAPI_PUBLIC_KEY = process.env.NEXT_PUBLIC_VAPI_PUBLIC_KEY ?? "";

type Status = "idle" | "connecting" | "live";
type VoiceConfig = {
  assistant: Record<string, unknown>;
  fallback_assistant: Record<string, unknown>;
  tools_enabled: boolean;
  note: string | null;
};
type VapiLike = {
  start: (assistant: Record<string, unknown>) => Promise<unknown>;
  stop: () => void;
  on: (event: string, cb: (arg: never) => void) => void;
  removeAllListeners?: () => void;
};

export function useVoiceCall(onTranscript: (role: "user" | "assistant", text: string) => void) {
  const [status, setStatus] = useState<Status>("idle");
  const [volume, setVolume] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);
  const vapiRef = useRef<VapiLike | null>(null);
  const cfgRef = useRef<VoiceConfig | null>(null);
  const retried = useRef(false);
  const statusRef = useRef<Status>("idle");
  const transcriptCb = useRef(onTranscript);
  const remembered = useRef(false);

  useEffect(() => {
    transcriptCb.current = onTranscript;
  }, [onTranscript]);

  const set = (s: Status) => {
    statusRef.current = s;
    setStatus(s);
  };

  const client = useCallback(async (): Promise<VapiLike> => {
    if (vapiRef.current) return vapiRef.current;
    const { default: Vapi } = await import("@vapi-ai/web");
    const v = new Vapi(VAPI_PUBLIC_KEY) as unknown as VapiLike;
    v.on("call-start", () => set("live"));
    v.on("call-end", () => {
      set("idle");
      setVolume(0);
      if (remembered.current) notifyChanged(MEMORY_DEPENDENTS); // final catch-up after the call
      remembered.current = false;
    });
    v.on("volume-level", (level: never) => setVolume(Number(level) || 0));
    v.on("message", (m: never) => {
      const msg = m as { type?: string; transcriptType?: string; role?: string; transcript?: string };
      if (msg.type === "transcript" && msg.transcriptType === "final" && msg.transcript) {
        transcriptCb.current(msg.role === "assistant" ? "assistant" : "user", msg.transcript);
      }
      // the assistant saved a preference through the server tool: refresh memory views once the write has landed
      if (msg.type && /tool|function/i.test(msg.type) && JSON.stringify(m).includes('"remember"')) {
        remembered.current = true;
        setTimeout(() => notifyChanged(MEMORY_DEPENDENTS), 1500);
      }
    });
    v.on("error", (e: never) => {
      const text = describe(e);
      if (statusRef.current === "connecting" && !retried.current && cfgRef.current) {
        retried.current = true; // primary model rejected: try the fallback once
        v.start(cfgRef.current.fallback_assistant).catch((err: unknown) => {
          setError(describe(err));
          set("idle");
        });
        return;
      }
      setError(text);
      set("idle");
    });
    vapiRef.current = v;
    return v;
  }, []);

  const start = useCallback(async (propertyId: string | null) => {
    if (!VAPI_PUBLIC_KEY) {
      setError("Voice conversations are not available right now.");
      return;
    }
    setError(null);
    set("connecting");
    retried.current = false;
    try {
      const q = propertyId ? `?property_id=${encodeURIComponent(propertyId)}` : "";
      const cfg = await engine<VoiceConfig>(`me/voice/config${q}`);
      cfgRef.current = cfg;
      setNote(cfg.note);
      const v = await client();
      await v.start(cfg.assistant);
    } catch (e) {
      setError(describe(e));
      set("idle");
    }
  }, [client]);

  const stop = useCallback(() => {
    vapiRef.current?.stop();
    set("idle");
    setVolume(0);
  }, []);

  useEffect(() => () => vapiRef.current?.stop(), []);

  return { status, volume, error, note, start, stop, available: Boolean(VAPI_PUBLIC_KEY) };
}

function describe(e: unknown): string {
  if (!e) return "Voice call failed.";
  if (typeof e === "string") return e;
  const o = e as { message?: unknown; error?: { message?: unknown; msg?: unknown }; errorMsg?: unknown };
  const m = o.error?.message ?? o.error?.msg ?? o.errorMsg ?? o.message;
  if (typeof m === "string") return m;
  if (Array.isArray(m)) return m.join("; ");
  if (e instanceof Error) return e.message;
  try {
    return JSON.stringify(e).slice(0, 200);
  } catch {
    return "Voice call failed.";
  }
}
