"use client";

import { AnimatePresence, motion } from "motion/react";
import Link from "next/link";
import { useState } from "react";
import StatusDot from "@/components/common/StatusDot";
import { issueTone } from "@/lib/text";
import type { ValidationIssue } from "@/lib/types";
import styles from "./invoice.module.css";

/** Validation results in the API's own words: errors first; click to jump to the field. */
const COLLAPSE_AFTER = 3; // a kind of issue with more entries than this shows the first two

export default function IssuesBar({ issues, onFocusField }: { issues: ValidationIssue[]; onFocusField: (field: string) => void }) {
  const [open, setOpen] = useState<Set<string>>(new Set());
  const ordered = [...issues].sort((a, b) => (a.severity === b.severity ? 0 : a.severity === "error" ? -1 : 1));
  const byCode = new Map<string, ValidationIssue[]>();
  for (const i of ordered) byCode.set(i.code, [...(byCode.get(i.code) ?? []), i]);
  const sorted: ValidationIssue[] = [];
  const hidden = new Map<string, number>();
  for (const [code, group] of byCode) {
    const collapse = group.length > COLLAPSE_AFTER && !open.has(code);
    sorted.push(...(collapse ? group.slice(0, 2) : group));
    if (collapse) hidden.set(code, group.length - 2);
  }
  if (sorted.length === 0) {
    return (
      <motion.p initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} className={styles.allGood}>
        <StatusDot tone="ok" /> All checks passed
      </motion.p>
    );
  }
  return (
    <ul className={styles.issues} aria-label="Checks that need attention">
      <AnimatePresence initial={false}>
        {sorted.map((i) => (
          <motion.li key={`${i.code}-${i.field}-${i.message}`} layout initial={{ opacity: 0, height: 0 }}
                     animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }} transition={{ duration: 0.25 }}
                     className={`${styles.issue} ${styles[issueTone(i.severity)]}`}>
            <button type="button" onClick={() => onFocusField(i.field?.startsWith("line_items") ? "line_items" : i.field ?? "")}>
              <StatusDot tone={issueTone(i.severity)} />
              <span>{i.message.charAt(0).toUpperCase() + i.message.slice(1)}</span>
            </button>
            {i.related_invoice_id && <Link href={`/invoices/${i.related_invoice_id}`} className={styles.related}>Open the other invoice</Link>}
            {hidden.has(i.code) && sorted.filter((x) => x.code === i.code).at(-1) === i && (
              <button type="button" className={styles.more} onClick={() => setOpen((o) => new Set(o).add(i.code))}>
                Show {hidden.get(i.code)} more like this
              </button>
            )}
          </motion.li>
        ))}
      </AnimatePresence>
    </ul>
  );
}
