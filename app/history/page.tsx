import type { Metadata } from "next";
import { History } from "@/components/app/history";
import { RequireAuth } from "@/components/app/require-auth";
import { clerkEnabled } from "@/lib/auth-config";

export const metadata: Metadata = { title: "History & memory · Green Home Score" };

export default function HistoryPage() {
  return (
    <RequireAuth enabled={clerkEnabled}>
      <History />
    </RequireAuth>
  );
}
