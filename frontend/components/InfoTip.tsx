import type { LucideIcon } from "lucide-react";
import { cn } from "@/lib/cn";
import { Tooltip } from "./Tooltip";

interface InfoTipProps {
  icon: LucideIcon;
  /** Short name for screen readers, e.g. "Unusual length". */
  label: string;
  /** The explanation shown on hover or keyboard focus. */
  text: string;
  className?: string;
}

/** An icon that explains itself on hover or focus. */
export function InfoTip({ icon: Icon, label, text, className }: InfoTipProps) {
  return (
    <Tooltip content={text} label={label} className={cn("p-0.5", className)}>
      <Icon aria-hidden className="size-3.5" strokeWidth={2} />
    </Tooltip>
  );
}
