"use client";

import { useSyncExternalStore } from "react";

// The dashboard records the home being viewed; the chat assistant follows it.
export const LAST_PROPERTY_KEY = "ghs:last-property";
export const PROPERTY_EVENT = "ghs:property";

function subscribe(onChange: () => void) {
  window.addEventListener(PROPERTY_EVENT, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(PROPERTY_EVENT, onChange);
    window.removeEventListener("storage", onChange);
  };
}

function read(): string | null {
  try {
    return window.localStorage.getItem(LAST_PROPERTY_KEY);
  } catch {
    return null;
  }
}

export function useCurrentHome(): string | null {
  return useSyncExternalStore(subscribe, read, () => null);
}
