import { audioSrc } from "@/lib/api";
import { cn } from "@/lib/cn";

const SIZES = {
  sm: { box: "h-14 w-10", text: "text-sm", px: [40, 56] },
  md: { box: "h-24 w-16", text: "text-xl", px: [64, 96] },
  lg: { box: "h-48 w-32", text: "text-4xl", px: [128, 192] },
} as const;

/** The cover image, or a plain cloth-bound placeholder with the title's initials. */
export function BookCover({
  title,
  coverUrl,
  size = "sm",
  className,
}: {
  title: string;
  coverUrl: string | null;
  size?: keyof typeof SIZES;
  className?: string;
}) {
  const { box, text, px } = SIZES[size];
  if (coverUrl) {
    return (
      // A plain img: the cover is already small and its URL carries a version for caching,
      // so Next's image optimiser would only add a second copy of it.
      // eslint-disable-next-line @next/next/no-img-element
      <img
        src={audioSrc(coverUrl)}
        alt=""
        width={px[0]}
        height={px[1]}
        loading="lazy"
        className={cn(box, "shrink-0 border border-rule object-cover", className)}
      />
    );
  }
  const initials = title
    .split(/\s+/)
    .filter((word) => /^[\p{L}\p{N}]/u.test(word))
    .slice(0, 2)
    .map((word) => word[0]?.toUpperCase())
    .join("");
  return (
    <span
      aria-hidden
      className={cn(
        box,
        "flex shrink-0 items-center justify-center border border-accent/30 bg-accent/10 font-serif text-accent",
        text,
        className,
      )}
    >
      {initials}
    </span>
  );
}
