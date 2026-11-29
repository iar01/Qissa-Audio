"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense } from "react";
import { cn } from "@/lib/cn";
import { requestUploadReset } from "@/lib/uploadReset";
import { useReviewSummary } from "@/lib/useReviewSummary";

const LINKS = [
  { href: "/", label: "Upload" },
  { href: "/books", label: "Books" },
  { href: "/uploads", label: "History" },
  { href: "/reviews", label: "Reviews" },
  { href: "/deliveries", label: "Deliveries" },
] as const;

/**
 * The pathname is request data, so on dynamic routes (/books/[bookId]) it must
 * sit inside Suspense. The fallback is the same list with nothing marked active.
 */
export function NavLinks() {
  return (
    <Suspense fallback={<NavList pathname={null} />}>
      <ActiveNavList />
    </Suspense>
  );
}

function ActiveNavList() {
  return <NavList pathname={usePathname()} />;
}

function NavList({ pathname }: { pathname: string | null }) {
  const openReviews = useReviewSummary()?.open ?? 0;
  return (
    <nav aria-label="Main">
      <ul className="flex gap-6 text-sm">
        {LINKS.map(({ href, label }) => {
          const active = pathname != null && (href === "/" ? pathname === "/" : pathname.startsWith(href));
          return (
            <li key={href}>
              <Link
                href={href}
                aria-current={active ? "page" : undefined}
                onClick={href === "/" ? requestUploadReset : undefined}
                className={cn(
                  "relative block py-4 text-ink-muted transition-colors hover:text-ink",
                  active && "text-ink after:absolute after:inset-x-0 after:-bottom-px after:h-0.5 after:bg-accent",
                )}
              >
                {label}
                {href === "/reviews" && openReviews > 0 && (
                  <span
                    aria-label={`${openReviews} waiting`}
                    className="ml-1.5 inline-flex h-4 min-w-4 items-center justify-center rounded-full bg-accent px-1 align-[0.1em] font-mono text-[0.625rem] leading-none text-paper tabular-nums"
                  >
                    {openReviews > 99 ? "99+" : openReviews}
                  </span>
                )}
              </Link>
            </li>
          );
        })}
      </ul>
    </nav>
  );
}
