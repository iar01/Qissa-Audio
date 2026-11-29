import { Suspense } from "react";
import { AuthorDetail } from "@/components/authors/AuthorDetail";
import { Loading } from "@/components/LoadState";

export default function AuthorPage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto w-full max-w-6xl px-6 py-12">
          <Loading label="Loading author" />
        </div>
      }
    >
      <AuthorDetail />
    </Suspense>
  );
}
