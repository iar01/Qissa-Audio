import { Suspense } from "react";
import { Loading } from "@/components/LoadState";
import { SpecInfo } from "@/components/upload/SpecPanel";
import { UploadWorkspace } from "@/components/upload/UploadWorkspace";

export default function UploadPage() {
  return (
    <div className="mx-auto w-full max-w-6xl px-6 py-12">
      <header className="max-w-2xl">
        <h1 className="font-serif text-4xl leading-[1.1] tracking-tight">Check chapters before they ship</h1>
        <p className="mt-4 text-base leading-relaxed text-ink-muted">
          Each file is measured against the retail audio spec, checked for an unusual length and compared with every
          earlier upload. A problem caught here saves a rejected book and two to three weeks.
        </p>
        <div className="mt-3">
          <SpecInfo />
        </div>
      </header>
      {/* The workspace reads ?book= from the URL, which is request data. */}
      <Suspense fallback={<Loading label="Loading" />}>
        <UploadWorkspace />
      </Suspense>
    </div>
  );
}
