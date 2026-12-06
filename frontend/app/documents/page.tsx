"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { motion } from "motion/react";
import { useDeferredValue, useState } from "react";
import Aurora from "@/components/aurora/Aurora";
import EmptyState from "@/components/common/EmptyState";
import ErrorState from "@/components/common/ErrorState";
import Skeleton from "@/components/common/Skeleton";
import DocumentRow from "@/components/documents/DocumentRow";
import FailedJobs from "@/components/documents/FailedJobs";
import styles from "@/components/documents/documents.module.css";
import glass from "@/components/glass/Glass.module.css";
import { listDocuments } from "@/lib/api";
import type { DocumentList } from "@/lib/types";

const FILTERS = [
  { key: "all", label: "All", statuses: [] as string[] },
  { key: "active", label: "In progress", statuses: ["queued", "processing"] },
  { key: "review", label: "Needs review", statuses: ["needs_review"] },
  { key: "done", label: "Completed", statuses: ["completed"] },
  { key: "failed", label: "Failed", statuses: ["failed"] },
];
const PAGE = 30;

async function load(statuses: string[], q: string, limit: number): Promise<DocumentList> {
  if (statuses.length <= 1) return listDocuments({ status: statuses[0], q: q || undefined, limit });
  // "In progress" spans two statuses: merge both lists, newest first
  const lists = await Promise.all(statuses.map((s) => listDocuments({ status: s, q: q || undefined, limit })));
  const items = lists.flatMap((l) => l.items).sort((a, b) => b.id - a.id).slice(0, limit);
  return { items, total: lists.reduce((n, l) => n + l.total, 0) };
}

export default function DocumentsPage() {
  const [filter, setFilter] = useState("all");
  const [text, setText] = useState("");
  const q = useDeferredValue(text.trim());
  const [limit, setLimit] = useState(PAGE);
  const statuses = FILTERS.find((f) => f.key === filter)!.statuses;

  const docs = useQuery({
    queryKey: ["documents", filter, q, limit],
    queryFn: () => load(statuses, q, limit),
    placeholderData: keepPreviousData,
    refetchInterval: 10_000,
  });

  return (
    <>
      <Aurora variant="calm" />
      <main className="page">
        <h1 className="title">Documents</h1>
        <p className="lead">Everything uploaded, newest first. Open a document to see its pages and the invoices found in it.</p>

        <div className={styles.filters}>
          <div className={styles.segments} role="group" aria-label="Filter by status">
            {FILTERS.map((f) => (
              <button key={f.key} type="button" className={styles.segment} aria-pressed={filter === f.key}
                      onClick={() => { setFilter(f.key); setLimit(PAGE); }}>
                {filter === f.key && <motion.i layoutId="doc-filter" className={styles.segmentBg} transition={{ duration: 0.25 }} />}
                <span>{f.label}</span>
              </button>
            ))}
          </div>
          <input className={styles.search} type="search" placeholder="Filter by file name" aria-label="Filter by file name"
                 value={text} onChange={(e) => { setText(e.target.value); setLimit(PAGE); }} />
        </div>

        {docs.isError ? (
          <ErrorState message={docs.error.message} onRetry={() => docs.refetch()} />
        ) : !docs.data ? (
          <Skeleton count={5} height={76} />
        ) : docs.data.items.length === 0 ? (
          filter === "all" && !q
            ? <EmptyState title="No documents yet" body="Upload invoices, receipts, scans or spreadsheets and they will appear here."
                          action={{ href: "/", label: "Upload documents" }} />
            : <EmptyState title="Nothing matches" body="No documents match this filter. Try another status or clear the name filter." />
        ) : (
          <>
            <ul className={styles.list}>
              {docs.data.items.map((d) => <DocumentRow key={d.id} doc={d} />)}
            </ul>
            <p className={styles.count}>Showing {docs.data.items.length} of {docs.data.total}</p>
            {docs.data.items.length < docs.data.total && (
              <div className={styles.more}>
                <button type="button" className={glass.button} onClick={() => setLimit((l) => l + PAGE)}>Show more</button>
              </div>
            )}
          </>
        )}

        <FailedJobs />
      </main>
    </>
  );
}
