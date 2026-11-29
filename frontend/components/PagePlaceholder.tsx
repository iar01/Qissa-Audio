import type { LucideIcon } from "lucide-react";

interface PagePlaceholderProps {
  title: string;
  description: string;
  icon: LucideIcon;
}

/** Temporary page body until the backend endpoints for this page exist. */
export function PagePlaceholder({ title, description, icon: Icon }: PagePlaceholderProps) {
  return (
    <div className="mx-auto w-full max-w-6xl px-6 py-12">
      <h1 className="font-serif text-4xl leading-[1.1] tracking-tight">{title}</h1>
      <div className="mt-10 flex items-start gap-3 border-t-2 border-ink pt-6 text-sm text-ink-muted">
        <Icon aria-hidden className="mt-0.5 size-4 shrink-0" />
        <p className="max-w-xl leading-relaxed">{description}</p>
      </div>
    </div>
  );
}
