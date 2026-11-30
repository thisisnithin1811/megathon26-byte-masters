"use client";

import { Show, SignInButton, SignUpButton, UserButton } from "@clerk/nextjs";

export function AuthControls({ enabled }: { enabled: boolean }) {
  if (!enabled) {
    return (
      <span className="demo-chip" title="Add the sign-in keys to .env.local to switch on accounts">
        Demo mode<span className="demo-chip-more">, no sign-in</span>
      </span>
    );
  }
  return (
    <>
      <Show when="signed-out">
        <SignInButton>
          <button className="btn ghost sm signin-btn">Sign in</button>
        </SignInButton>
        <SignUpButton>
          <button className="btn sm">Sign up</button>
        </SignUpButton>
      </Show>
      <Show when="signed-in">
        <UserButton />
      </Show>
    </>
  );
}
