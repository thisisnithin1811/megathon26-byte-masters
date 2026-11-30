import type { Metadata } from "next";
import { Methodology } from "@/components/app/methodology";

export const metadata: Metadata = { title: "Methodology · Green Home Score" };

export default function MethodologyPage() {
  return <Methodology />;
}
