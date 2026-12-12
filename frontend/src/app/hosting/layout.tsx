import type { ReactNode } from "react";
import { HostGate } from "@/components/hosting/HostGate";

export default function HostingLayout({ children }: { children: ReactNode }) {
  return <HostGate>{children}</HostGate>;
}
