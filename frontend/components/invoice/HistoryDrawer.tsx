"use client";

import { AnimatePresence, motion } from "motion/react";
import { useEffect, useRef } from "react";
import { relativeTime } from "@/lib/text";
import { FIELD_LABELS, type Correction } from "@/lib/types";
import styles from "./invoice.module.css";

const label = (f: string) => FIELD_LABELS[f] ?? (f === "line_items" ? "Line items" : f);
const val = (v: string | null, f: string) => (f === "line_items" ? "" : v ?? "empty");

/** Who changed what, when (the backend keeps this as an append-only audit trail). */
export default function HistoryDrawer({ open, corrections, onClose }: { open: boolean; corrections: Correction[]; onClose: () => void }) {
  const closeBtn = useRef<HTMLButtonElement>(null);
  const opener = useRef<HTMLElement | null>(null);
  useEffect(() => {
    if (open) {
      opener.current = document.activeElement as HTMLElement | null;
      closeBtn.current?.focus();
    } else if (opener.current) {
      opener.current.focus();
      opener.current = null;
    }
  }, [open]);
  return (
    <AnimatePresence>
      {open && (
        <motion.aside initial={{ x: 40, opacity: 0 }} animate={{ x: 0, opacity: 1 }} exit={{ x: 40, opacity: 0 }}
                      transition={{ duration: 0.25, ease: [0.2, 0.8, 0.2, 1] }} className={styles.drawer} aria-label="Correction history"
                      onKeyDown={(e) => { if (e.key === "Escape") onClose(); }}>
          <div className={styles.drawerHead}>
            <h2 className={styles.h2}>Correction history</h2>
            <button ref={closeBtn} type="button" onClick={onClose} aria-label="Close history">×</button>
          </div>
          {corrections.length === 0 ? <p className={styles.muted}>No corrections yet. Values you change are recorded here.</p> : (
            <ol className={styles.history}>
              {[...corrections].reverse().map((c, i) => (
                <li key={i}>
                  <strong>{label(c.field)}</strong>
                  {c.field === "line_items" ? <span>Line items were edited</span>
                    : <span><s>{val(c.old_value, c.field)}</s> → {val(c.new_value, c.field)}</span>}
                  <small>{c.corrected_by}, {relativeTime(c.created_at)}</small>
                </li>))}
            </ol>
          )}
        </motion.aside>
      )}
    </AnimatePresence>
  );
}
