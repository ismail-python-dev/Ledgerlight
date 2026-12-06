"use client";

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { motion } from "motion/react";
import Link from "next/link";
import StatusDot from "@/components/common/StatusDot";
import glass from "@/components/glass/Glass.module.css";
import { getDocument, getStatus, reprocess } from "@/lib/api";
import { canRetry, errorSentence, resultSentence, stageProgress, stageSentence } from "@/lib/text";
import type { Stage } from "@/lib/types";
import type { QItem } from "@/lib/uploadQueue";
import styles from "./QueueCard.module.css";

const STEPS: { label: string; stages: Stage[] }[] = [
  { label: "Uploaded", stages: ["queued"] },
  { label: "Reading", stages: ["reading"] },
  { label: "Extracting", stages: ["extracting"] },
  { label: "Checking", stages: ["checking", "indexing"] },
];
const TERMINAL = new Set(["completed", "needs_review", "failed"]);

function fileType(name: string): string {
  const ext = name.split(".").pop()?.toLowerCase() ?? "";
  return ext === "jpeg" ? "jpg" : ext === "tif" ? "tiff" : ext;
}
const size = (b: number) => (b > 1_048_576 ? `${(b / 1_048_576).toFixed(1)} MB` : `${Math.max(1, Math.round(b / 1024))} KB`);

export default function QueueCard({ item, onDismiss }: { item: QItem; onDismiss: (key: string) => void }) {
  return (
    <motion.li layout initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, scale: 0.98 }}
               transition={{ duration: 0.28, ease: [0.2, 0.8, 0.2, 1] }} className={`${glass.panel} ${styles.card}`}>
      {item.docId ? <Processing item={item} docId={item.docId} /> : <Sending item={item} onDismiss={onDismiss} />}
    </motion.li>
  );
}

function Icon({ scanning }: { scanning: boolean }) {
  return (
    <span className={`${styles.icon} ${scanning ? styles.scanning : ""}`} aria-hidden="true">
      <i style={{ top: 10 }} /><i style={{ top: 18, right: 18 }} /><i style={{ top: 28 }} /><i style={{ top: 36, right: 14 }} />
    </span>
  );
}

function Sending({ item, onDismiss }: { item: QItem; onDismiss: (key: string) => void }) {
  const problem = item.state === "rejected" || item.state === "error";
  const line =
    item.state === "sending" ? `Uploading — ${Math.round(item.progress * 100)}%`
      : item.state === "rate_limited" || item.state === "waiting" ? "Waiting to upload"
        : item.error ?? "This file was not accepted.";
  return (
    <>
      <Icon scanning={false} />
      <div className={styles.body}>
        <h3 className={styles.name}>{item.name} <span className={styles.size}>{size(item.size)}</span></h3>
        <p className={problem ? styles.problem : styles.line} aria-live="polite">{line}</p>
        {item.state === "sending" && <Progress value={item.progress} />}
      </div>
      {problem && <button type="button" className={glass.button} onClick={() => onDismiss(item.key)}>Dismiss</button>}
    </>
  );
}

function Progress({ value }: { value: number }) {
  return (
    <div className={styles.track} role="progressbar" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(value * 100)}>
      <motion.i className={styles.fill} animate={{ width: `${Math.max(3, value * 100)}%` }} transition={{ duration: 0.35 }} />
    </div>
  );
}

function Processing({ item, docId }: { item: QItem; docId: number }) {
  const qc = useQueryClient();
  const status = useQuery({
    queryKey: ["status", docId],
    queryFn: () => getStatus(docId),
    refetchInterval: (q) => (q.state.data && TERMINAL.has(q.state.data.status) ? false : 1500),
  });
  const s = status.data;
  const done = !!s && TERMINAL.has(s.status);
  const detail = useQuery({ queryKey: ["document", docId], queryFn: () => getDocument(docId), enabled: done });
  const type = fileType(item.name);

  const retry = async () => {
    await reprocess(docId);
    await qc.invalidateQueries({ queryKey: ["status", docId] });
  };

  if (!s) {
    return (<><Icon scanning={false} /><div className={styles.body}><h3 className={styles.name}>{item.name}</h3>
      <p className={status.isError ? styles.problem : styles.line}>{status.isError ? status.error.message : "Uploaded"}</p></div></>);
  }

  const failed = s.status === "failed";
  const result = done && !failed && detail.data ? resultSentence(detail.data) : null;
  const href = detail.data?.invoices.length === 1 ? `/invoices/${detail.data.invoices[0].id}` : `/documents/${docId}`;
  const current = STEPS.findIndex((st) => st.stages.includes(s.stage));

  return (
    <>
      <Icon scanning={!done && s.stage === "reading"} />
      <div className={styles.body}>
        <h3 className={styles.name}>
          <Link href={`/documents/${docId}`} className={styles.link}>{item.name}</Link>
          {item.duplicateOf ? <span className={styles.size}>(uploaded before)</span> : null}
        </h3>
        <p className={failed ? styles.problem : styles.line} aria-live="polite">
          {failed ? errorSentence(s.error_code, s.error) : result ? result.line : stageSentence(s, type)}
        </p>
        {!done && (
          <>
            <ol className={styles.steps}>
              {STEPS.map((st, i) => (
                <li key={st.label} className={i < current || s.stage === "done" ? styles.stepDone : i === current ? styles.stepNow : ""}>
                  {st.label}
                </li>
              ))}
            </ol>
            <Progress value={stageProgress(s)} />
          </>
        )}
      </div>
      <div className={styles.side}>
        {!done && <><strong>{Math.round(stageProgress(s) * 100)}%</strong><span>in progress</span></>}
        {failed && canRetry(s.error_code, s.error) && <button type="button" className={glass.button} onClick={retry}>Try again</button>}
        {result?.badge && (
          <Link href={result.badge.tone === "review" ? href : `/documents/${docId}`} className={styles.result}>
            <span className={`${styles.pill} ${styles[result.badge.tone]}`}>
              <StatusDot tone={result.badge.tone} /> {result.badge.text}
            </span>
            {result.reason && <span className={styles.reason}>{result.reason}</span>}
          </Link>
        )}
        {done && !failed && result && !result.badge && <Link href={`/documents/${docId}`} className={glass.button}>Open</Link>}
      </div>
    </>
  );
}
