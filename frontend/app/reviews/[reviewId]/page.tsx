import { Suspense } from "react";
import { Loading } from "@/components/LoadState";
import { ReviewDetail } from "@/components/reviews/ReviewDetail";

export default function ReviewPage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto w-full max-w-6xl px-6 py-12">
          <Loading label="Loading review" />
        </div>
      }
    >
      <ReviewDetail />
    </Suspense>
  );
}
