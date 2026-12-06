"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect } from "react";
import FileGlyph from "@/components/common/FileGlyph";
import StatusDot, { type Tone } from "@/components/common/StatusDot";
import glass from "@/components/glass/Glass.module.css";
import { getStatus, reprocess } from "@/lib/api";
import { canRetry, errorSentence, relativeTime, stageProgress, stageSentence } from "@/lib/text";
import type { DocumentOut } from "@/lib/types";
import styles from "./documents.module.css";

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
const ACTIVE = new Set(["queued", "processing"]);
const SHEETS = new Set(["xlsx", "xls", "csv"]);

export default function DocumentRow({ doc }: { doc: DocumentOut }) {
  const qc = useQueryClient();
  const active = ACTIVE.has(doc.status);
  const status = useQuery({
    queryKey: ["status", doc.id],
    queryFn: () => getStatus(doc.id),
    enabled: active,
    refetchInterval: (q) => (q.state.data && !ACTIVE.has(q.state.data.status) ? false : 1500),
  });
  const retry = useMutation({
    mutationFn: () => reprocess(doc.id),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["documents"] }),
  });

  const live = status.data;
  const finished = active && !!live && !ACTIVE.has(live.status);
  // a finished poll means the list entry is stale: refresh the list once
  useEffect(() => {
    if (finished) void qc.invalidateQueries({ queryKey: ["documents"] });
  }, [finished, qc]);

  let tone: Tone = "ok";
  let words = "All checks passed";
  if (doc.status === "needs_review") { tone = "review"; words = "Needs review"; }
  else if (doc.status === "failed") { tone = "error"; words = errorSentence(doc.error_code, doc.error); }
  else if (active) { tone = "working"; words = live ? stageSentence(live, doc.file_type) : "Waiting to start"; }

  return (
    <li className={`${glass.panel} ${styles.row}`}>
      <FileGlyph type={doc.file_type} />
      <div className={styles.main}>
        <Link href={`/documents/${doc.id}`} className={styles.name}>{doc.filename}</Link>
        <p className={styles.meta}>
          {doc.page_count !== null && <span>{SHEETS.has(doc.file_type) ? plural(doc.page_count, "sheet", "sheets") : plural(doc.page_count, "page", "pages")}</span>}
          {doc.status !== "failed" && !active && <span>{plural(doc.invoice_count, "invoice", "invoices")}</span>}
          <span>{relativeTime(doc.created_at)}</span>
        </p>
      </div>
      <div className={styles.state}>
        <span className={`${styles.status} ${styles[tone]}`} aria-live={active ? "polite" : undefined}>
          <StatusDot tone={tone} pulse={active} /> {words}
        </span>
        {doc.status === "failed" && canRetry(doc.error_code, doc.error) && (
          <button type="button" className={glass.button} onClick={() => retry.mutate()} disabled={retry.isPending}>
            {retry.isPending ? "Reprocessing…" : "Reprocess"}
          </button>
        )}
      </div>
      {active && live && <span className={styles.line} style={{ width: `${stageProgress(live) * 100}%` }} aria-hidden="true" />}
    </li>
  );
}
