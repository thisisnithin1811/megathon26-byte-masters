import { SignIn } from "@clerk/nextjs";
import Link from "next/link";
import { Suspense } from "react";
import { clerkEnabled } from "@/lib/auth-config";

export default function SignInPage() {
  return (
    <main id="main" className="flex w-full flex-1 items-center justify-center py-12">
      {clerkEnabled ? (
        <Suspense>
          <SignIn />
        </Suspense>
      ) : (
        <div className="card" style={{ maxWidth: 460 }}>
          <h1 style={{ fontSize: "1.5rem", marginBottom: ".5rem" }}>Sign-in is not configured yet</h1>
          <p className="muted">
            Add <code>NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY</code> and <code>CLERK_SECRET_KEY</code> to <code>.env.local</code>{" "}
            to switch on sign-in. Until then the app runs in demo mode.
          </p>
          <Link className="btn" href="/dashboard">
            Continue in demo mode
          </Link>
        </div>
      )}
    </main>
  );
}
