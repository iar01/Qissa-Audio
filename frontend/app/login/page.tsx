import type { Metadata } from "next";
import { LoginForm } from "@/components/auth/LoginForm";

export const metadata: Metadata = { title: "Sign in · Qissa" };

export default function LoginPage() {
  return (
    <div className="mx-auto w-full max-w-sm px-6 py-20">
      <h1 className="font-serif text-4xl leading-[1.1] tracking-tight">Sign in</h1>
      <p className="mt-3 text-sm leading-relaxed text-ink-muted">
        Use the email and password your admin gave you. Accounts are added by an admin; there is no sign-up.
      </p>
      <LoginForm />
    </div>
  );
}
