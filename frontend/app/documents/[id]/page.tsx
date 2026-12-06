"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { motion } from "motion/react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import Aurora from "@/components/aurora/Aurora";
import ErrorState from "@/components/common/ErrorState";
import FileGlyph from "@/components/common/FileGlyph";
import Skeleton from "@/components/common/Skeleton";
import StatusDot from "@/components/common/StatusDot";
import glass from "@/components/glass/Glass.module.css";
import PageRail from "@/components/source/PageRail";
import PageViewer from "@/components/source/PageViewer";
import SheetTables from "@/components/source/SheetTables";
import Timeline from "@/components/source/Timeline";
import { fileUrl, getDocument, getStatus, reprocess } from "@/lib/api";
import { canRetry, cardTone, errorSentence, formatDate, money, relativeTime, resultSentence, stageSentence } from "@/lib/text";
import type { InvoiceSummary } from "@/lib/types";
import styles from "./document.module.css";

const SHEETS = new Set(["xlsx", "xls", "csv"]);
const ACTIVE = new Set(["queued", "processing"]);
const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;

export default function DocumentPage() {
  const id = Number(useParams<{ id: string }>().id);
  const qc = useQueryClient();
  const doc = useQuery({ queryKey: ["document", id], queryFn: () => getDocument(id) });
  const active = !!doc.data && ACTIVE.has(doc.data.status);
  // poll the small status endpoint while processing; reload the full details only when the stage moves on
  const status = useQuery({ queryKey: ["status", id], queryFn: () => getStatus(id), enabled: active, refetchInterval: 1500 });
  const step = status.data ? `${status.data.status}/${status.data.stage}/${status.data.invoices_done}` : null;
  useEffect(() => {
    if (step) void qc.invalidateQueries({ queryKey: ["document", id] });
  }, [step, id, qc]);
  const retry = useMutation({ mutationFn: () => reprocess(id), onSuccess: () => qc.invalidateQueries({ queryKey: ["document", id] }) });
  const [page, setPage] = useState(1);
  const [hover, setHover] = useState<[number, number] | null>(null);
  // stuck for over 30 minutes in queued/processing: offer a reprocess (checked off-render, the clock is impure)
  const [stale, setStale] = useState(false);
  const updatedAt = doc.data?.updated_at;
  useEffect(() => {
    if (!active || !updatedAt) return;
    const check = () => setStale(Date.now() - Date.parse(updatedAt) > 30 * 60_000);
    const t = setInterval(check, 60_000);
    const first = setTimeout(check, 0);
    return () => { clearInterval(t); clearTimeout(first); };
  }, [active, updatedAt]);

  if (doc.isError) {
    return (<><Aurora variant="calm" /><main className="page">
      <ErrorState message={doc.error.message} onRetry={() => doc.refetch()} /></main></>);
  }
  if (!doc.data) {
    return (<><Aurora variant="calm" /><main className="page"><Skeleton height={56} /><div style={{ height: 20 }} />
      <Skeleton height={420} /></main></>);
  }

  const d = doc.data;
  const sheet = SHEETS.has(d.file_type);
  const pageCount = d.page_count ?? 0;
  const failed = d.status === "failed";
  const result = !failed && !active ? resultSentence(d) : null;
  const statusLine = failed ? errorSentence(d.error_code, d.error)
    : active ? (status.data ? stageSentence(status.data, d.file_type) : "Waiting to start")
      : result?.line ?? "";
  const tone = failed ? "error" : active ? "working" : d.status === "needs_review" ? "review" : "ok";

  return (
    <>
      <Aurora variant="calm" />
      <main className={`page ${styles.page}`}>
        <header className={styles.header}>
          <FileGlyph type={d.file_type} />
          <div className={styles.titleBox}>
            <h1 className={styles.title}>{d.filename}</h1>
            <p className={styles.facts}>
              {pageCount > 0 && <span>{plural(pageCount, sheet ? "sheet" : "page", sheet ? "sheets" : "pages")}</span>}
              <span>uploaded {relativeTime(d.created_at)}</span>
              <a href={fileUrl(d.id)} className={styles.download}>Download original</a>
            </p>
          </div>
          <div className={styles.headerState}>
            <span className={`${styles.statusLine} ${styles[tone]}`} aria-live="polite"><StatusDot tone={tone} pulse={active} /> {statusLine}</span>
            {((failed && canRetry(d.error_code, d.error)) || (active && stale)) && (
              <button type="button" className={glass.button} onClick={() => retry.mutate()} disabled={retry.isPending}>
                {retry.isPending ? "Reprocessing…" : "Reprocess"}
              </button>
            )}
          </div>
        </header>

        <div className={styles.split}>
          <section className={styles.source} aria-label="Original document">
            {sheet ? (
              <SheetTables docId={d.id} />
            ) : pageCount > 0 ? (
              <div className={styles.pages}>
                <PageRail docId={d.id} pageCount={pageCount} current={page} highlight={hover} onSelect={setPage} />
                <PageViewer docId={d.id} page={Math.min(page, pageCount)} pageCount={pageCount} onPage={setPage} />
              </div>
            ) : (
              <div className={`${glass.panel} ${styles.noSource}`}>{failed ? "The file couldn't be opened, so there are no pages to show." : "Pages appear here once the file is read."}</div>
            )}
          </section>

          <aside className={styles.side}>
            <section>
              <h2 className={styles.h2}>Found in this document</h2>
              {d.invoices.length === 0 ? (
                <p className={styles.muted}>{active ? "Invoices appear here as they are extracted." : failed ? "Nothing could be extracted." : "No invoice was found in this file."}</p>
              ) : (
                <ul className={styles.cards}>
                  {d.invoices.map((inv, i) => (
                    <InvoiceCard key={inv.id} inv={inv} index={i} sheet={sheet}
                                 onHover={(on) => setHover(on && inv.page_start ? [inv.page_start, inv.page_end ?? inv.page_start] : null)}
                                 onShow={() => inv.page_start && setPage(inv.page_start)} />
                  ))}
                </ul>
              )}
            </section>
            {d.jobs.length > 0 && (
              <section className={`${glass.panel} ${styles.timelineBox}`}>
                <h2 className={styles.h2}>How it was processed</h2>
                <Timeline jobs={d.jobs} />
              </section>
            )}
          </aside>
        </div>
      </main>
    </>
  );
}

function InvoiceCard({ inv, index, sheet, onHover, onShow }: {
  inv: InvoiceSummary; index: number; sheet: boolean; onHover: (on: boolean) => void; onShow: () => void;
}) {
  const where = sheet ? (inv.sheet_name ? `Sheet ${inv.sheet_name}` : null)
    : inv.page_start ? (inv.page_end && inv.page_end !== inv.page_start ? `Pages ${inv.page_start}–${inv.page_end}` : `Page ${inv.page_start}`) : null;
  const tone = cardTone(inv);
  return (
    <motion.li initial={{ opacity: 0, y: 8 }} animate={{ opacity: 1, y: 0 }} transition={{ delay: Math.min(index, 8) * 0.03, duration: 0.25 }}
               onMouseEnter={() => { onHover(true); onShow(); }} onMouseLeave={() => onHover(false)} onFocus={() => onHover(true)} onBlur={() => onHover(false)}>
      <Link href={`/invoices/${inv.id}`} className={`${glass.panel} ${styles.card}`}>
        <div className={styles.cardTop}>
          <h3>{inv.invoice_number ?? "Invoice without a number"}</h3>
          <strong>{money(inv.total, inv.currency)}</strong>
        </div>
        <p className={styles.cardMeta}>
          <span>{inv.supplier_name ?? "Unknown supplier"}</span>
          {inv.invoice_date && <span>{formatDate(inv.invoice_date)}</span>}
          {where && <span>{where}</span>}
        </p>
        <p className={`${styles.cardState} ${styles[tone]}`}>
          <StatusDot tone={tone} /> {inv.top_issue ?? "All checks passed"}
        </p>
      </Link>
    </motion.li>
  );
}
