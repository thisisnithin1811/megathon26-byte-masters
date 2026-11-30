import type { Metadata } from "next";
import { Portfolio } from "@/components/app/portfolio";
import { RequireAuth } from "@/components/app/require-auth";

export const metadata: Metadata = { title: "Portfolio · Green Home Score" };

export default function PortfolioPage() {
  return (
    <RequireAuth>
      <Portfolio />
    </RequireAuth>
  );
}
