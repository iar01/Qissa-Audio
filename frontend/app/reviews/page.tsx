import { ReviewList } from "@/components/reviews/ReviewList";

export default function ReviewsPage() {
  return (
    <div className="mx-auto w-full max-w-6xl px-6 py-12">
      <header className="max-w-2xl">
        <h1 className="font-serif text-4xl leading-[1.1] tracking-tight">Reviews</h1>
        <p className="mt-4 text-base leading-relaxed text-ink-muted">
          A chapter ships with one file. When a different recording arrives for a chapter that already has one, it waits
          here until you listen to both and choose. The other file is kept, never deleted.
        </p>
      </header>
      <div className="mt-10 border-t-2 border-ink">
        <ReviewList />
      </div>
    </div>
  );
}
