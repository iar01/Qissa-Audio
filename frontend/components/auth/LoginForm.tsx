"use client";

import { LoaderCircle, LogIn } from "lucide-react";
import { useId, useState, type FormEvent } from "react";
import { signIn } from "@/lib/api";
import { safeNext } from "@/lib/auth";

export function LoginForm() {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const emailId = useId();
  const passwordId = useId();
  const errorId = useId();

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await signIn(email.trim(), password);
      // A full load, so every part of the page starts again as the signed-in user.
      window.location.assign(safeNext(new URLSearchParams(window.location.search).get("next")));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not sign in.");
      setBusy(false);
    }
  };

  const field =
    "mt-1.5 block h-10 w-full border border-rule-strong bg-paper-raised px-3 text-sm text-ink placeholder:text-ink-faint focus:border-ink";

  return (
    <form onSubmit={(event) => void submit(event)} className="mt-8 flex flex-col gap-5" noValidate>
      <div>
        <label htmlFor={emailId} className="text-sm font-medium">
          Email
        </label>
        <input
          id={emailId}
          type="email"
          autoComplete="username"
          autoFocus
          required
          maxLength={254}
          value={email}
          onChange={(event) => setEmail(event.target.value)}
          aria-describedby={error ? errorId : undefined}
          className={field}
        />
      </div>
      <div>
        <label htmlFor={passwordId} className="text-sm font-medium">
          Password
        </label>
        <input
          id={passwordId}
          type="password"
          autoComplete="current-password"
          required
          maxLength={200}
          value={password}
          onChange={(event) => setPassword(event.target.value)}
          aria-describedby={error ? errorId : undefined}
          className={field}
        />
      </div>
      {error && (
        <p id={errorId} role="alert" className="text-sm text-fail">
          {error}
        </p>
      )}
      <button
        type="submit"
        disabled={busy || !email.trim() || !password}
        className="inline-flex h-10 items-center justify-center gap-2 bg-ink text-sm font-medium text-paper transition-colors hover:bg-accent disabled:opacity-50"
      >
        {busy ? <LoaderCircle aria-hidden className="size-4 animate-spin" /> : <LogIn aria-hidden className="size-4" />}
        Sign in
      </button>
    </form>
  );
}
