"use client";

import { usePathname } from "next/navigation";
import { Suspense, type ReactNode } from "react";
import { LOGIN_PATH } from "@/lib/api";

/**
 * Hides the header's navigation, live status and account on the sign-in page, where they
 * would only ask the API for things a signed-out visitor cannot have.
 *
 * The pathname is request data on dynamic routes, so it sits inside Suspense. Those routes are
 * never the sign-in page, so the fallback is simply the content.
 */
export function SignedInOnly({ children }: { children: ReactNode }) {
  return (
    <Suspense fallback={children}>
      <Gate>{children}</Gate>
    </Suspense>
  );
}

function Gate({ children }: { children: ReactNode }) {
  return usePathname() === LOGIN_PATH ? null : children;
}
