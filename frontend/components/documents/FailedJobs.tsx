"use client";

import { useQuery } from "@tanstack/react-query";
import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { useState } from "react";
import glass from "@/components/glass/Glass.module.css";
import { failedJobs } from "@/lib/api";
import type { FailedJob } from "@/lib/types";
import styles from "./documents.module.css";

const STAGE_WORDS: Record<string, string> = {
  ingest: "Opening the file", page: "Reading a page", extract: "Extracting an invoice",
  finalize: "Checking totals and duplicates", index: "Preparing search",
};

export function failureWords(j: FailedJob): string {
  if (j.stage === "page" && j.page_no) return `Page ${j.page_no} couldn't be read.`;
  return `${STAGE_WORDS[j.stage] ?? "Processing"} failed${j.status === "dead" ? " after several attempts" : ""}.`;
}

/** Failed processing steps across all documents; hidden when there are none. */
export default function FailedJobs() {
  const [open, setOpen] = useState(false);
  const { data } = useQuery({ queryKey: ["jobs", "failed"], queryFn: failedJobs, refetchInterval: 15_000 });
  if (!data?.length) return null;
  return (
    <section className={`${glass.panel} ${styles.failed}`}>
      <button type="button" className={styles.failedToggle} aria-expanded={open} onClick={() => setOpen((o) => !o)}>
        {data.length} failed {data.length === 1 ? "step" : "steps"} <span aria-hidden="true">{open ? "−" : "+"}</span>
      </button>
      <AnimatePresence initial={false}>
        {open && (
          <motion.ul initial={{ height: 0, opacity: 0 }} animate={{ height: "auto", opacity: 1 }} exit={{ height: 0, opacity: 0 }}
                     transition={{ duration: 0.25 }} className={styles.failedList}>
            {data.map((j) => (
              <li key={j.id}>
                <Link href={`/documents/${j.document_id}`}>{j.filename}</Link>
                <span>{failureWords(j)}</span>
                {j.error && <small title={j.error}>{j.error}</small>}
              </li>
            ))}
          </motion.ul>
        )}
      </AnimatePresence>
    </section>
  );
}
