import { SignUp } from "@clerk/nextjs";
import Link from "next/link";
import { Suspense } from "react";
import { clerkEnabled } from "@/lib/auth-config";

export default function SignUpPage() {
  return (
    <main id="main" className="flex w-full flex-1 items-center justify-center py-12">
      {clerkEnabled ? (
        <Suspense>
          <SignUp />
        </Suspense>
      ) : (
        <div className="card" style={{ maxWidth: 460 }}>
          <h1 style={{ fontSize: "1.5rem", marginBottom: ".5rem" }}>Sign-up is not configured yet</h1>
          <p className="muted">Add the sign-in keys to <code>.env.local</code> to switch on accounts.</p>
          <Link className="btn" href="/dashboard">
            Continue in demo mode
          </Link>
        </div>
      )}
    </main>
  );
}
