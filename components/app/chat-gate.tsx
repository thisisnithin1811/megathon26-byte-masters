"use client";

import { Show } from "@clerk/nextjs";
import { ChatWidget } from "./chat-widget";

// The assistant answers only about the signed-in user's own data, so it is shown to signed-in users only.
export function ChatGate() {
  return (
    <Show when="signed-in">
      <ChatWidget />
    </Show>
  );
}
