import type { Metadata } from "next";
import { Portfolio } from "@/components/app/portfolio";
import { RequireAuth } from "@/components/app/require-auth";
import { clerkEnabled } from "@/lib/auth-config";

export const metadata: Metadata = { title: "Portfolio · Green Home Score" };

export default function PortfolioPage() {
  return (
    <RequireAuth enabled={clerkEnabled}>
      <Portfolio />
    </RequireAuth>
  );
}
