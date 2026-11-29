import { DeliveriesList } from "@/components/deliveries/DeliveriesList";

export default function DeliveriesPage() {
  return (
    <div className="mx-auto w-full max-w-6xl px-6 py-12">
      <header className="max-w-2xl">
        <h1 className="font-serif text-4xl leading-[1.1] tracking-tight">Deliveries</h1>
        <p className="mt-4 text-base leading-relaxed text-ink-muted">
          Where each book stands with each retailer. Books appear here once a package is downloaded or a status is set
          on the book page. The retailers have no upload API, so the status is what you record from their portal.
        </p>
      </header>
      <div className="mt-10 border-t-2 border-ink">
        <DeliveriesList />
      </div>
    </div>
  );
}
