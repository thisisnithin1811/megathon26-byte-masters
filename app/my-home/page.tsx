import type { Metadata } from "next";
import { RequireAuth } from "@/components/app/require-auth";
import { MyHome } from "@/components/myhome/my-home";

export const metadata: Metadata = { title: "My home · Green Home Score" };

export default function MyHomePage() {
  return (
    <RequireAuth>
      <MyHome />
    </RequireAuth>
  );
}
