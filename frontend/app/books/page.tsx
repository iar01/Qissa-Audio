import { BookList } from "@/components/books/BookList";

export default function BooksPage() {
  return (
    <div className="mx-auto w-full max-w-6xl px-6 py-12">
      <header className="max-w-2xl">
        <h1 className="font-serif text-4xl leading-[1.1] tracking-tight">Books</h1>
        <p className="mt-4 text-base leading-relaxed text-ink-muted">
          Create a book with just its title and add chapters whenever they are ready. Open a book to listen or edit its
          details.
        </p>
      </header>
      <div className="mt-10">
        <BookList />
      </div>
    </div>
  );
}
