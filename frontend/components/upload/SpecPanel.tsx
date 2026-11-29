import { Info, X } from "lucide-react";

const SPEC = [
  { label: "Format", value: "MP3, MPEG-1 Layer III" },
  { label: "Bitrate", value: "192 kbps or higher, constant" },
  { label: "Sample rate", value: "44.1 kHz" },
  { label: "Length", value: "1 to 120 min per file" },
  { label: "Duplicates", value: "None, exact or re-encoded" },
];

/** A small "What retailers accept" button; the spec opens in a popover, so the page stays clean.
 * Uses the browser's popover attribute: no script, closes on Esc or a click outside. */
export function SpecInfo() {
  return (
    <>
      <button
        type="button"
        popoverTarget="retail-spec"
        className="inline-flex items-center gap-1.5 text-sm text-ink-muted underline decoration-rule-strong underline-offset-4 transition-colors hover:text-ink hover:decoration-ink"
      >
        <Info aria-hidden className="size-4" />
        What retailers accept
      </button>
      <div
        id="retail-spec"
        popover="auto"
        className="m-auto w-[min(26rem,calc(100vw-2rem))] border border-ink bg-paper p-6 text-ink backdrop:bg-ink/30"
      >
        <button
          type="button"
          popoverTarget="retail-spec"
          popoverTargetAction="hide"
          aria-label="Close"
          className="float-right inline-flex size-8 items-center justify-center text-ink-muted hover:bg-paper-sunken hover:text-ink"
        >
          <X aria-hidden className="size-4" />
        </button>
        <SpecPanel />
      </div>
    </>
  );
}

function SpecPanel() {
  return (
    <section aria-labelledby="spec-heading">
      <h2 id="spec-heading" className="font-serif text-lg leading-snug">
        What retailers accept
      </h2>
      <dl className="mt-3 divide-y divide-rule text-sm">
        {SPEC.map(({ label, value }) => (
          <div key={label} className="flex justify-between gap-4 py-2">
            <dt className="text-ink-muted">{label}</dt>
            <dd className="text-right font-mono text-[0.8125rem] text-ink">{value}</dd>
          </div>
        ))}
      </dl>
      <p className="mt-3 text-xs leading-relaxed text-ink-faint">
        Based on the ACX audio submission requirements used by Audible. One failing chapter gets the whole book
        rejected.
      </p>
    </section>
  );
}
