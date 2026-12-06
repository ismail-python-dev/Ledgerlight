"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { motion } from "motion/react";
import Link from "next/link";
import { useState } from "react";
import Aurora from "@/components/aurora/Aurora";
import EmptyState from "@/components/common/EmptyState";
import ErrorState from "@/components/common/ErrorState";
import Skeleton from "@/components/common/Skeleton";
import StatusDot from "@/components/common/StatusDot";
import glass from "@/components/glass/Glass.module.css";
import { search, stats } from "@/lib/api";
import { formatDate, money } from "@/lib/text";
import styles from "./review.module.css";

const PAGE = 30;

export default function ReviewPage() {
  const [limit, setLimit] = useState(PAGE);
  const queue = useQuery({
    queryKey: ["review", limit],
    queryFn: () => search({ needs_review: true, sort: "newest", limit }),
    placeholderData: keepPreviousData,
    refetchInterval: 10_000,
  });
  const counts = useQuery({ queryKey: ["stats"], queryFn: stats, refetchInterval: 10_000 });
  const total = counts.data?.needs_review;

  return (
    <>
      <Aurora variant="calm" />
      <main className="page">
        <h1 className="title">Needs review</h1>
        <p className="lead">
          {total === undefined ? "Invoices that failed a check or were read with low confidence."
            : total === 0 ? "Every processed invoice passed its checks."
              : `${total} ${total === 1 ? "invoice needs" : "invoices need"} review`}
        </p>

        <div className={styles.body}>
          {queue.isError ? <ErrorState message={queue.error.message} onRetry={() => queue.refetch()} />
            : !queue.data ? <Skeleton count={4} height={84} />
              : queue.data.length === 0 ? (
                <EmptyState title="Nothing needs review" body="When an invoice fails a check, or a value was hard to read, it appears here."
                            action={{ href: "/", label: "Upload documents" }} />
              ) : (
                <>
                  <ol className={styles.list}>
                    {queue.data.map((h, i) => (
                      <motion.li key={h.invoice_id ?? `${h.document_id}-${i}`} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }}
                                 transition={{ delay: Math.min(i, 10) * 0.025, duration: 0.25 }}>
                        <Link href={`/invoices/${h.invoice_id}?queue=1`} className={`${glass.panel} ${styles.item}`}>
                          <div className={styles.what}>
                            <h2>{h.invoice_number ?? "Invoice without a number"}</h2>
                            <p><span>{h.supplier_name ?? "Unknown supplier"}</span>{h.invoice_date && <span>{formatDate(h.invoice_date)}</span>}</p>
                          </div>
                          <p className={styles.why}>
                            <StatusDot tone="review" />
                            <span>{h.top_issue ? h.top_issue.charAt(0).toUpperCase() + h.top_issue.slice(1) : "Some values were read with low confidence"}</span>
                          </p>
                          <div className={styles.side}>
                            <strong>{money(h.total, h.currency)}</strong>
                            <span>{h.filename}</span>
                          </div>
                        </Link>
                      </motion.li>
                    ))}
                  </ol>
                  {total !== undefined && queue.data.length < total && (
                    <div className={styles.more}><button type="button" className={glass.button} onClick={() => setLimit((l) => l + PAGE)}>Show more</button></div>
                  )}
                </>
              )}
        </div>
      </main>
    </>
  );
}
