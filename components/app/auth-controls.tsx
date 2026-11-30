"use client";

import { Show, SignInButton, SignUpButton, UserButton } from "@clerk/nextjs";

export function AuthControls() {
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
