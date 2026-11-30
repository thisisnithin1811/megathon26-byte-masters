"use client";

import { Show } from "@clerk/nextjs";
import { ChatWidget } from "./chat-widget";

// The assistant answers only about the signed-in user's own data, so it is shown to signed-in users
// (or to everyone in demo mode, where all visitors share the demo identity).
export function ChatGate({ clerkEnabled }: { clerkEnabled: boolean }) {
  if (!clerkEnabled) return <ChatWidget />;
  return (
    <Show when="signed-in">
      <ChatWidget />
    </Show>
  );
}
