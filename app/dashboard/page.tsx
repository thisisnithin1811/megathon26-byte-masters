import type { Metadata } from "next";
import { Dashboard } from "@/components/app/dashboard";
import { RequireAuth } from "@/components/app/require-auth";
import { clerkEnabled } from "@/lib/auth-config";

export const metadata: Metadata = { title: "My home · Green Home Score" };

export default function DashboardPage() {
  return (
    <RequireAuth enabled={clerkEnabled}>
      <Dashboard />
    </RequireAuth>
  );
}
