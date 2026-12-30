import { useEffect, useState } from "react";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { apiRequest } from "@/lib/api/client";

type EventPage = {
  rows: {
    event_id: string;
    component: string;
    movement_id: string;
    delivery: string;
    attempts: number;
    last_error: string;
    review: string;
  }[];
  has_more: boolean;
};

export function InventoryEventReview() {
  const [page, setPage] = useState(1);
  const [revision, refresh] = useState(0);
  const [result, setResult] = useState<EventPage | null>();
  useEffect(() => {
    let current = true;
    apiRequest<EventPage>(`/finance/inventory-review/?page=${page}`)
      .then(({ data }) => { if (current) setResult(data); })
      .catch(() => { if (current) setResult(null); });
    return () => { current = false; };
  }, [page, revision]);

  function load(next: number) {
    setResult(undefined);
    setPage(next);
    refresh((n) => n + 1);
  }

  return (
    <Card className="space-y-3">
      <h3 className="font-semibold">Inventory event review</h3>
      <p className="text-sm text-muted">
        Delivery tracks the outbox only. Confirm the journal and approved accounting policy separately.
        Ask Inventory to review incomplete source records.
      </p>
      {result === undefined && <p role="status">Loading inventory events…</p>}
      {result === null && <p role="alert">Unable to load inventory events.</p>}
      {result?.rows.length === 0 && <p>No scoped inventory events on this page.</p>}
      {result?.rows.map((row) => (
        <div key={row.event_id} className="break-words border-t py-2 text-sm">
          <strong>{row.component.replaceAll("_", " ")}</strong> · {row.delivery} · {row.attempts} attempts
          <p>Movement {row.movement_id}</p>
          <p>Event {row.event_id}</p>
          <p>{row.review.replaceAll("_", " ").toLowerCase()} {row.last_error}</p>
        </div>
      ))}
      <div className="flex flex-wrap items-center gap-2">
        <Button disabled={page === 1} onClick={() => load(page - 1)}>Previous</Button>
        Page {page}
        <Button disabled={!result?.has_more} onClick={() => load(page + 1)}>Next</Button>
        <Button onClick={() => load(page)}>Refresh events</Button>
      </div>
    </Card>
  );
}
