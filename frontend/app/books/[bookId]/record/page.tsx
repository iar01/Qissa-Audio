import { Suspense } from "react";
import { Loading } from "@/components/LoadState";
import { RecordStudio } from "@/components/record/RecordStudio";

export default function RecordPage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto w-full max-w-6xl px-6 py-12">
          <Loading label="Opening the studio" />
        </div>
      }
    >
      <RecordStudio />
    </Suspense>
  );
}
