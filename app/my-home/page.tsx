import type { Metadata } from "next";
import { RequireAuth } from "@/components/app/require-auth";
import { MyHome } from "@/components/myhome/my-home";
import { clerkEnabled } from "@/lib/auth-config";

export const metadata: Metadata = { title: "My home · Green Home Score" };

export default function MyHomePage() {
  return (
    <RequireAuth enabled={clerkEnabled}>
      <MyHome />
    </RequireAuth>
  );
}
