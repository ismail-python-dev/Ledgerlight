"use client";

import { useQuery } from "@tanstack/react-query";
import { useParams, useSearchParams } from "next/navigation";
import Aurora from "@/components/aurora/Aurora";
import ErrorState from "@/components/common/ErrorState";
import Skeleton from "@/components/common/Skeleton";
import InvoiceReview from "@/components/invoice/InvoiceReview";
import { getDocument, getInvoice, search } from "@/lib/api";

export default function InvoicePage() {
  const id = Number(useParams<{ id: string }>().id);
  const inQueue = useSearchParams().get("queue") === "1";
  const inv = useQuery({ queryKey: ["invoice", id], queryFn: () => getInvoice(id) });
  const doc = useQuery({ queryKey: ["document", inv.data?.document_id], queryFn: () => getDocument(inv.data!.document_id), enabled: !!inv.data });
  const queue = useQuery({ queryKey: ["review-queue"], queryFn: () => search({ needs_review: true, sort: "newest", limit: 100 }), enabled: inQueue });

  let nav: { prev?: number; next?: number; position?: string } | undefined;
  if (inQueue && queue.data) {
    const ids = queue.data.map((h) => h.invoice_id).filter((x): x is number => x !== null);
    const at = ids.indexOf(id);
    nav = at === -1
      ? { next: ids[0], position: ids.length ? `${ids.length} still need review` : "The queue is empty" }
      : { prev: ids[at - 1], next: ids[at + 1], position: `${at + 1} of ${ids.length} in the queue` };
  }

  const error = inv.error ?? doc.error;
  return (
    <>
      <Aurora variant="calm" />
      <main className="page" style={{ maxWidth: 1360 }}>
        {error ? <ErrorState message={error.message} onRetry={() => { void inv.refetch(); void doc.refetch(); }} />
          : !inv.data || !doc.data ? <Skeleton height={520} />
            : <InvoiceReview key={inv.data.id} invoice={inv.data} pageCount={doc.data.page_count ?? 0} fileType={doc.data.file_type} queue={nav} />}
      </main>
    </>
  );
}
