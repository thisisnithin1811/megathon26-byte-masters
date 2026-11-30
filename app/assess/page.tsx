import type { Metadata } from "next";
import { AssessFormLazy } from "@/components/app/assess-form-lazy";
import { RequireAuth } from "@/components/app/require-auth";
import { clerkEnabled } from "@/lib/auth-config";

export const metadata: Metadata = { title: "Home details · Green Home Score" };

export default function AssessPage() {
  return (
    <RequireAuth enabled={clerkEnabled}>
      <main id="main">
        <div className="page-head">
          <div>
            <span className="eyebrow">Your own home</span>
            <h1 className="page-h">Home Details</h1>
            <p className="lead">
              Fill in what you know. Anything left out is estimated and flagged, never set to zero.
            </p>
          </div>
        </div>
        <AssessFormLazy />
      </main>
    </RequireAuth>
  );
}
