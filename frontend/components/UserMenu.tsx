"use client";

import { LogOut } from "lucide-react";
import { useEffect, useState } from "react";
import { LOGIN_PATH, fetchMe, signOut } from "@/lib/api";
import type { SignedInUser } from "@/lib/types";

/** Who is signed in, and a way to sign out. */
export function UserMenu() {
  const [user, setUser] = useState<SignedInUser | null>(null);
  const [leaving, setLeaving] = useState(false);

  useEffect(() => {
    const controller = new AbortController();
    fetchMe(controller.signal)
      .then(setUser)
      .catch(() => undefined); // a 401 already sends the browser to the sign-in page
    return () => controller.abort();
  }, []);

  const leave = async () => {
    setLeaving(true);
    await signOut();
    window.location.assign(LOGIN_PATH);
  };

  return (
    <div className="flex items-center gap-3 border-l border-rule pl-6 text-sm">
      {user && <span className="hidden max-w-40 truncate text-ink lg:inline">{user.name}</span>}
      <button
        type="button"
        disabled={leaving}
        onClick={() => void leave()}
        className="inline-flex items-center gap-1.5 text-ink-muted transition-colors hover:text-ink disabled:opacity-50"
      >
        <LogOut aria-hidden className="size-4" />
        <span className="hidden sm:inline">Sign out</span>
        <span className="sr-only sm:hidden">Sign out</span>
      </button>
    </div>
  );
}
