import type { Metadata } from "next";
import { RequireAuth } from "@/components/app/require-auth";
import { Leaderboard } from "@/components/myhome/leaderboard";
import { clerkEnabled } from "@/lib/auth-config";

export const metadata: Metadata = { title: "Leaderboard · Green Home Score" };

export default function LeaderboardPage() {
  return (
    <RequireAuth enabled={clerkEnabled}>
      <Leaderboard />
    </RequireAuth>
  );
}
