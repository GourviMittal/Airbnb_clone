"use client";

import { ArrowRight, CheckCircle2, Home, LogIn, Sparkles, UserPlus } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { Avatar } from "@/components/common/Avatar";
import { useSession } from "@/components/providers/SessionProvider";
import { useToast } from "@/components/providers/ToastProvider";
import { api } from "@/lib/api";

type Mode = "login" | "signup";

/** Host authentication page shown when a guest clicks "Become a host". */
export default function BecomeAHostPage() {
  const router = useRouter();
  const toast = useToast();
  const { user, users, switchUser, loginAsUser, refreshUser } = useSession();

  const [mode, setMode] = useState<Mode>("login");
  const [loginEmail, setLoginEmail] = useState("");
  const [name, setName] = useState("");
  const [signupEmail, setSignupEmail] = useState("");
  const [location, setLocation] = useState("");
  const [bio, setBio] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const hosts = users.filter((u) => u.is_host);

  async function finishHostAuth(hostUser: Awaited<ReturnType<typeof api.hostLogin>>, message: string) {
    if (loginAsUser) loginAsUser(hostUser);
    else {
      await refreshUser();
      switchUser(hostUser.id);
    }
    toast(message);
    router.push("/hosting");
  }

  async function submitLogin(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (!loginEmail.trim()) {
      setError("Enter your host email address.");
      return;
    }
    setBusy(true);
    try {
      const host = await api.hostLogin(loginEmail.trim());
      await finishHostAuth(host, `Logged in as host ${host.name}`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not log in as host");
      setBusy(false);
    }
  }

  async function submitSignup(e: FormEvent) {
    e.preventDefault();
    setError(null);
    if (name.trim().length < 2) {
      setError("Enter your full name (at least 2 characters).");
      return;
    }
    if (!signupEmail.trim()) {
      setError("Enter an email address.");
      return;
    }
    setBusy(true);
    try {
      const host = await api.hostSignup({
        name: name.trim(),
        email: signupEmail.trim(),
        ...(location.trim() ? { location: location.trim() } : {}),
        ...(bio.trim() ? { bio: bio.trim() } : {}),
      });
      await finishHostAuth(host, `Welcome as a host, ${host.name}!`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create host account");
      setBusy(false);
    }
  }

  async function upgradeCurrentGuest() {
    if (!user) return;
    setError(null);
    setBusy(true);
    try {
      const upgraded = await api.becomeHost();
      await finishHostAuth(upgraded, `${upgraded.name} is now a host!`);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not upgrade account");
      setBusy(false);
    }
  }

  if (user?.is_host) {
    return (
      <div className="mx-auto max-w-xl px-6 py-20 text-center">
        <div className="mx-auto mb-5 flex h-14 w-14 items-center justify-center rounded-full bg-green-100 text-green-800 dark:bg-green-950 dark:text-green-200">
          <CheckCircle2 className="h-7 w-7" />
        </div>
        <h1 className="text-[28px] font-semibold">You&apos;re signed in as a host</h1>
        <p className="mt-2 text-muted">
          Signed in as <span className="font-semibold text-ink">{user.name}</span>. Head to Host your house to create listings, manage your calendar, and track reservations.
        </p>
        <div className="mt-8 flex flex-wrap justify-center gap-3">
          <Link href="/hosting" className="btn-brand inline-flex items-center gap-2 rounded-lg px-6 py-3 font-semibold">
            <Home className="h-4 w-4" /> Host your house
          </Link>
          <Link href="/hosting/listings/new" className="rounded-lg border border-line px-6 py-3 font-semibold hover:border-ink">
            Create new listing
          </Link>
        </div>
      </div>
    );
  }

  const input =
    "w-full rounded-lg border border-line bg-transparent px-4 py-3 text-sm outline-none focus:border-ink focus:ring-1 focus:ring-ink";

  return (
    <div className="mx-auto max-w-4xl px-6 py-12">
      <div className="mb-10 text-center">
        <span className="inline-flex items-center gap-1.5 rounded-full bg-brand/10 px-3.5 py-1 text-xs font-semibold text-brand">
          <Sparkles className="h-3.5 w-3.5" /> Airbnb Hosting
        </span>
        <h1 className="mt-4 text-[32px] font-semibold leading-tight md:text-[38px]">
          Become a host
        </h1>
        <p className="mx-auto mt-2 max-w-xl text-[15px] text-muted">
          Log in to an existing host account or sign up as a host to unlock <span className="font-semibold text-ink">Host your house</span>, publish properties, and manage guest bookings.
        </p>
      </div>

      <div className="grid gap-8 md:grid-cols-[1.15fr_0.85fr]">
        <div className="rounded-2xl border border-line bg-surface p-6 shadow-sm sm:p-8">
          <div className="mb-6 grid grid-cols-2 rounded-xl bg-surface-soft p-1">
            <button
              type="button"
              onClick={() => {
                setMode("login");
                setError(null);
              }}
              className={`flex items-center justify-center gap-2 rounded-lg py-2.5 text-sm font-semibold transition ${
                mode === "login" ? "bg-surface text-ink shadow-sm" : "text-muted hover:text-ink"
              }`}
            >
              <LogIn className="h-4 w-4" /> Log in as Host
            </button>
            <button
              type="button"
              onClick={() => {
                setMode("signup");
                setError(null);
              }}
              className={`flex items-center justify-center gap-2 rounded-lg py-2.5 text-sm font-semibold transition ${
                mode === "signup" ? "bg-surface text-ink shadow-sm" : "text-muted hover:text-ink"
              }`}
            >
              <UserPlus className="h-4 w-4" /> Sign up as Host
            </button>
          </div>

          {error && (
            <p role="alert" className="mb-5 rounded-lg bg-brand/10 px-4 py-3 text-sm font-semibold text-brand">
              {error}
            </p>
          )}

          {mode === "login" ? (
            <form onSubmit={submitLogin} className="space-y-4">
              <div>
                <label htmlFor="host-login-email" className="mb-1.5 block text-sm font-semibold">
                  Host email
                </label>
                <input
                  id="host-login-email"
                  type="email"
                  value={loginEmail}
                  onChange={(e) => setLoginEmail(e.target.value)}
                  placeholder="maya@example.com"
                  className={input}
                />
              </div>
              <button
                type="submit"
                disabled={busy}
                className="btn-brand flex w-full items-center justify-center gap-2 rounded-lg py-3.5 font-semibold disabled:opacity-50"
              >
                {busy ? "Logging in…" : "Log in as host"} <ArrowRight className="h-4 w-4" />
              </button>
            </form>
          ) : (
            <form onSubmit={submitSignup} className="space-y-4">
              <div>
                <label htmlFor="host-signup-name" className="mb-1.5 block text-sm font-semibold">
                  Full name
                </label>
                <input
                  id="host-signup-name"
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. Elena Brooks"
                  className={input}
                />
              </div>
              <div>
                <label htmlFor="host-signup-email" className="mb-1.5 block text-sm font-semibold">
                  Email address
                </label>
                <input
                  id="host-signup-email"
                  type="email"
                  value={signupEmail}
                  onChange={(e) => setSignupEmail(e.target.value)}
                  placeholder="elena@example.com"
                  className={input}
                />
              </div>
              <div>
                <label htmlFor="host-signup-location" className="mb-1.5 block text-sm font-semibold">
                  City / Location <span className="font-normal text-muted">(optional)</span>
                </label>
                <input
                  id="host-signup-location"
                  value={location}
                  onChange={(e) => setLocation(e.target.value)}
                  placeholder="e.g. Goa, India"
                  className={input}
                />
              </div>
              <div>
                <label htmlFor="host-signup-bio" className="mb-1.5 block text-sm font-semibold">
                  Short host bio <span className="font-normal text-muted">(optional)</span>
                </label>
                <textarea
                  id="host-signup-bio"
                  rows={3}
                  value={bio}
                  onChange={(e) => setBio(e.target.value)}
                  placeholder="Tell guests a little about you and your hosting style..."
                  className={input}
                />
              </div>
              <button
                type="submit"
                disabled={busy}
                className="btn-brand flex w-full items-center justify-center gap-2 rounded-lg py-3.5 font-semibold disabled:opacity-50"
              >
                {busy ? "Creating host account…" : "Create host account"} <ArrowRight className="h-4 w-4" />
              </button>
            </form>
          )}
        </div>

        <aside className="space-y-6">
          <div className="rounded-2xl border border-line bg-surface p-6">
            <h2 className="text-lg font-semibold">Demo host accounts</h2>
            <p className="mt-1 text-sm text-muted">
              Click any host below to log in immediately as that host.
            </p>
            <div className="mt-4 space-y-2">
              {hosts.map((h) => (
                <button
                  key={h.id}
                  type="button"
                  disabled={busy}
                  onClick={() => {
                    setError(null);
                    setBusy(true);
                    if (loginAsUser) loginAsUser(h);
                    else switchUser(h.id);
                    toast(`Logged in as host ${h.name}`);
                    router.push("/hosting");
                  }}
                  className="flex w-full items-center gap-3 rounded-xl border border-line-soft p-3 text-left transition hover:border-ink hover:bg-surface-soft disabled:opacity-50"
                >
                  <Avatar user={h} size={40} />
                  <div className="min-w-0 flex-1">
                    <div className="truncate font-semibold">{h.name}</div>
                    <div className="truncate text-xs text-muted">{h.location ?? "Host"}</div>
                  </div>
                  <ArrowRight className="h-4 w-4 shrink-0 text-muted" />
                </button>
              ))}
            </div>
          </div>

          {user && !user.is_host && (
            <div className="rounded-2xl border border-line bg-surface-soft/50 p-6">
              <div className="flex items-center gap-3">
                <Avatar user={user} size={40} />
                <div>
                  <div className="text-sm font-semibold">Upgrade {user.name}</div>
                  <div className="text-xs text-muted">Turn your current guest account into a host</div>
                </div>
              </div>
              <button
                type="button"
                disabled={busy}
                onClick={upgradeCurrentGuest}
                className="mt-4 w-full rounded-lg border border-ink bg-surface py-2.5 text-sm font-semibold transition hover:bg-surface-soft disabled:opacity-50"
              >
                Upgrade current account to Host
              </button>
            </div>
          )}
        </aside>
      </div>
    </div>
  );
}
