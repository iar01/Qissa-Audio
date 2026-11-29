import { Suspense } from "react";
import { BookDetail } from "@/components/books/BookDetail";
import { Loading } from "@/components/LoadState";

export default function BookPage() {
  return (
    <Suspense
      fallback={
        <div className="mx-auto w-full max-w-6xl px-6 py-12">
          <Loading label="Loading book" />
        </div>
      }
    >
      <BookDetail />
    </Suspense>
  );
}
