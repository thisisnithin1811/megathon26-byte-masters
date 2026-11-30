import type { Metadata } from "next";
import { History } from "@/components/app/history";
import { RequireAuth } from "@/components/app/require-auth";

export const metadata: Metadata = { title: "History & memory · Green Home Score" };

export default function HistoryPage() {
  return (
    <RequireAuth>
      <History />
    </RequireAuth>
  );
}
