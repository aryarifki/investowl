"use client";

import { useSearchParams } from "next/navigation";

import CTExplorer from "@/components/explorer/CTExplorer";
import ExplorerDashboard from "@/components/explorer/ExplorerDashboard";

export default function ExplorerPageSwitch() {
  const searchParams = useSearchParams();
  const source = searchParams.get("source");
  return source === "snapshot" ? <ExplorerDashboard /> : <CTExplorer />;
}
