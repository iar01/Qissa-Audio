import { HistoryList } from "@/components/history/HistoryList";

export default function HistoryPage() {
  return (
    <div className="mx-auto w-full max-w-6xl px-6 py-12">
      <header className="max-w-2xl">
        <h1 className="font-serif text-4xl leading-[1.1] tracking-tight">Upload history</h1>
        <p className="mt-4 text-base leading-relaxed text-ink-muted">
          Every file ever checked, newest first. Duplicates, replaced takes and files that were not kept stay here too,
          so you can always see what came in and what happened to it.
        </p>
      </header>
      <div className="mt-10 border-t-2 border-ink">
        <HistoryList />
      </div>
    </div>
  );
}
