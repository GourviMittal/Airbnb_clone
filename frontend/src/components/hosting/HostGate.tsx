"use client";

import { ArrowRight, Home, ShieldCheck } from "lucide-react";
import Link from "next/link";
import type { ReactNode } from "react";
import { useSession } from "@/components/providers/SessionProvider";

/** Guards all /hosting/* pages so only authenticated host accounts can access Host your house tools. */
export function HostGate({ children }: { children: ReactNode }) {
  const { user } = useSession();

  if (user === null) {
    return (
      <div className="mx-auto max-w-[1280px] px-6 py-12 xl:px-10">
        <div className="skeleton h-64 rounded-2xl" />
      </div>
    );
  }

  if (!user.is_host) {
    return (
      <div className="mx-auto max-w-xl px-6 py-20 text-center">
        <div className="mx-auto mb-5 flex h-14 w-14 items-center justify-center rounded-full bg-brand/10 text-brand">
          <Home className="h-7 w-7" />
        </div>
        <h1 className="text-[28px] font-semibold leading-tight">Become a host to access Host your house</h1>
        <p className="mt-3 text-[15px] text-muted">
          You&apos;re currently signed in as a guest (<span className="font-semibold text-ink">{user.name}</span>). Log in as a host or sign up for a host account to publish listings, manage pricing, and track reservations.
        </p>
        <div className="mt-8 flex flex-wrap items-center justify-center gap-3">
          <Link href="/become-a-host" className="btn-brand inline-flex items-center gap-2 rounded-lg px-6 py-3 font-semibold">
            Become a host <ArrowRight className="h-4 w-4" />
          </Link>
          <Link href="/" className="rounded-lg border border-line px-6 py-3 font-semibold hover:border-ink">
            Back to Explore
          </Link>
        </div>
        <p className="mt-6 flex items-center justify-center gap-2 text-xs text-muted">
          <ShieldCheck className="h-4 w-4 text-brand" /> Host dashboard, listings, and calendar unlock automatically once signed in as a host.
        </p>
      </div>
    );
  }

  return <>{children}</>;
}
