"""Minimal Google Gemini client (REST generateContent through httpx; no extra SDK or native code).

Environment:
  GEMINI_API_KEY   required for the LLM path (get one free at https://aistudio.google.com/apikey)
  GEMINI_MODEL     default below. If a model is retired (404), times out, or rejects a setting, the client
                   moves on through GEMINI_FALLBACK_MODELS and then FALLBACK_MODELS, so the demo keeps working
  LLM_TIMEOUT_S    per-model request timeout (default 15)
  LLM_DISABLED=1   force the deterministic template everywhere

Thinking: Gemini 3.x models think before answering, and thought tokens count against maxOutputTokens.
We ask for the lowest supported level and reserve room for it (THINKING_HEADROOM), so answers are not cut off.
Gemini 2.x models take thinkingBudget 0 instead.
"""
from __future__ import annotations

import os
import time
from typing import Dict, List, Optional, Tuple

import httpx

DEFAULT_MODEL = "gemini-3.5-flash"
# Measured on this project's key (2026-10): 3.5-flash ~3 s with low thinking, 3.5-flash-lite ~2 s.
# gemini-2.5-flash is retired for new keys; 3.7/3.8-flash did not answer within 25 s.
FALLBACK_MODELS = ["gemini-3.5-flash-lite", "gemini-3-flash-preview", "gemini-flash-latest"]
API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
PROVIDER = "Google Gemini"
THINKING_HEADROOM = 1200


class GeminiError(RuntimeError):
    pass


def enabled() -> bool:
    return bool(os.getenv("GEMINI_API_KEY", "").strip()) and os.getenv("LLM_DISABLED", "0") != "1"


def model_name() -> str:
    return os.getenv("GEMINI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL


def _candidates() -> List[str]:
    extra = [m.strip() for m in os.getenv("GEMINI_FALLBACK_MODELS", "").split(",") if m.strip()]
    return list(dict.fromkeys([model_name(), *extra, *FALLBACK_MODELS]))


def _thinking(model: str) -> Optional[Dict]:
    if model.startswith("gemini-2."):
        return {"thinkingBudget": 0}
    if model.startswith("gemini-3") and "lite" not in model:
        return {"thinkingLevel": "low"}
    return None


def _body(system: str, user: str, temperature: float, max_tokens: int, model: str,
          json_schema: Optional[Dict], thinking: bool = True) -> Dict:
    think = _thinking(model) if thinking else None
    gen: Dict = {"temperature": temperature,
                 "maxOutputTokens": max_tokens + (THINKING_HEADROOM if model.startswith("gemini-3") else 0)}
    if think:
        gen["thinkingConfig"] = think
    if json_schema is not None:
        gen["responseMimeType"] = "application/json"
        gen["responseSchema"] = json_schema
    return {"systemInstruction": {"parts": [{"text": system}]},
            "contents": [{"role": "user", "parts": [{"text": user}]}],
            "generationConfig": gen}


def generate_content(system: str, contents: List[Dict], *, temperature: float = 0.2, max_tokens: int = 700,
                     json_schema: Optional[Dict] = None, tools: Optional[List[Dict]] = None,
                     model: Optional[str] = None) -> Tuple[Dict, str, int]:
    """Low-level call with a full conversation. Returns (candidate content, model_used, latency_ms).

    `contents` are Gemini turns ({"role": "user"|"model", "parts": [...]}). For function calling pass
    `tools` (functionDeclarations) and send the returned content back unchanged on the next turn
    (Gemini 3 attaches thought signatures to function-call parts and requires them back).
    Pass `model` to pin the model that started a tool-calling conversation."""
    key = os.getenv("GEMINI_API_KEY", "").strip()
    if not key:
        raise GeminiError("GEMINI_API_KEY not set")
    timeout = float(os.getenv("LLM_TIMEOUT_S", "15"))
    tried: List[str] = []
    t0 = time.perf_counter()
    for name in ([model] if model else _candidates()):
        for thinking in (True, False):
            body = _body(system, "", temperature, max_tokens, name, json_schema, thinking)
            body["contents"] = contents
            if tools:
                body["tools"] = [{"functionDeclarations": tools}]
            try:
                r = httpx.post(API.format(model=name), headers={"x-goog-api-key": key}, json=body, timeout=timeout)
            except httpx.HTTPError as e:
                tried.append(f"{name}: {type(e).__name__}")
                break  # slow or unreachable model: try the next one
            if r.status_code == 400 and "thinking" in r.text.lower() and thinking:
                continue  # this model rejects the thinking setting: same model, without it
            if r.status_code != 200:
                tried.append(f"{name}: HTTP {r.status_code}")
                if r.status_code in (401, 403):
                    raise GeminiError(f"{name}: HTTP {r.status_code} {r.text[:200]}")  # bad key: no point trying others
                break
            data = r.json()
            cands = data.get("candidates") or []
            if not cands:
                tried.append(f"{name}: blocked ({data.get('promptFeedback', {}).get('blockReason', 'unknown')})")
                break
            content = cands[0].get("content") or {}
            parts = content.get("parts") or []
            has_call = any("functionCall" in p for p in parts)
            has_text = any(p.get("text", "").strip() and not p.get("thought") for p in parts)
            if not (has_call or has_text) or cands[0].get("finishReason") == "MAX_TOKENS":
                tried.append(f"{name}: incomplete ({cands[0].get('finishReason')})")
                break
            return {"role": "model", "parts": parts}, name, int(1000 * (time.perf_counter() - t0))
    raise GeminiError("no usable Gemini model: " + "; ".join(tried))


def text_of(content: Dict) -> str:
    return "".join(p.get("text", "") for p in content.get("parts", []) if not p.get("thought")).strip()


def generate(system: str, user: str, *, temperature: float = 0.2, max_tokens: int = 700,
             json_schema: Optional[Dict] = None) -> Tuple[str, str, int]:
    """Single-turn text. Returns (text, model_used, latency_ms). Raises GeminiError when no model answers."""
    content, model, ms = generate_content(system, [{"role": "user", "parts": [{"text": user}]}],
                                          temperature=temperature, max_tokens=max_tokens, json_schema=json_schema)
    text = text_of(content)
    if not text:
        raise GeminiError(f"{model}: empty response")
    return text, model, ms
