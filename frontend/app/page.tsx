"use client";

import { AnimatePresence, motion } from "motion/react";
import { useCallback, useEffect, useRef, useState } from "react";
import Aurora from "@/components/aurora/Aurora";
import Lens from "@/components/upload/Lens";
import QueueCard from "@/components/upload/QueueCard";
import { useUploadQueue } from "@/lib/uploadQueue";
import styles from "./upload.module.css";

const FORMATS = ["PDF", "JPG", "PNG", "TIFF", "XLSX", "XLS", "CSV"];
const ease = [0.2, 0.8, 0.2, 1] as const;

export default function UploadPage() {
  const { items, add, dismiss, ready } = useUploadQueue();
  const [dragging, setDragging] = useState(false);
  const [gather, setGather] = useState<{ x: number; y: number } | null>(null);
  const lensBox = useRef<HTMLDivElement>(null);
  const depth = useRef(0);
  const hasItems = items.length > 0;

  const lensCentre = useCallback(() => {
    const r = lensBox.current?.getBoundingClientRect();
    return r ? { x: r.left + r.width / 2, y: r.top + r.height / 2 } : null;
  }, []);

  // the whole window is a drop target; the lens reacts and the aurora flows into it
  useEffect(() => {
    const hasFiles = (e: DragEvent) => Array.from(e.dataTransfer?.types ?? []).includes("Files");
    const enter = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth.current += 1;
      setDragging(true);
      setGather(lensCentre());
    };
    const over = (e: DragEvent) => { if (hasFiles(e)) e.preventDefault(); };
    const leave = () => {
      depth.current = Math.max(0, depth.current - 1);
      if (depth.current === 0) { setDragging(false); setGather(null); }
    };
    const drop = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      depth.current = 0;
      setDragging(false);
      setGather(null);
      add(Array.from(e.dataTransfer?.files ?? []));
    };
    window.addEventListener("dragenter", enter);
    window.addEventListener("dragover", over);
    window.addEventListener("dragleave", leave);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragenter", enter);
      window.removeEventListener("dragover", over);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("drop", drop);
    };
  }, [add, lensCentre]);

  return (
    <>
      <Aurora variant="vivid" gatherTo={gather} />
      <main className={`page ${styles.page} ${hasItems ? styles.working : ""}`} style={{ visibility: ready ? "visible" : "hidden" }}>
        <motion.section layout className={styles.hero} transition={{ duration: 0.45, ease }}>
          <AnimatePresence mode="popLayout" initial={false}>
            {hasItems ? (
              <motion.div key="working" className={styles.heading} initial={{ opacity: 0, y: 8 }}
                          animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.3 }}>
                <h1 className={styles.titleSmall}>Reading your documents</h1>
                <p className={styles.sub}>You can leave this page; processing continues in the background.</p>
              </motion.div>
            ) : (
              <motion.div key="arrive" className={styles.heading} initial={{ opacity: 0, y: 14 }}
                          animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -10 }} transition={{ duration: 0.6, ease }}>
                <h1 className={styles.display}>Drop the paperwork.<br />We&apos;ll read every line.</h1>
                <p className={styles.sub}>Invoices, receipts, scans and spreadsheets become checked, searchable data.</p>
              </motion.div>
            )}
          </AnimatePresence>

          <motion.div layout ref={lensBox} className={styles.lensSlot} transition={{ duration: 0.45, ease }}>
            <Lens onFiles={add} dragging={dragging} compact={hasItems} />
          </motion.div>

          {!hasItems && (
            <div className={styles.meta}>
              <ul className={styles.formats} aria-label="Accepted file types">
                {FORMATS.map((f) => <li key={f}>{f}</li>)}
              </ul>
              <p className={styles.note}>Up to 200 MB and 2,000 pages per file</p>
            </div>
          )}
        </motion.section>

        {hasItems && (
          <ul className={styles.queue} aria-label="Uploaded files">
            <AnimatePresence initial={false}>
              {[...items].reverse().map((item) => <QueueCard key={item.key} item={item} onDismiss={dismiss} />)}
            </AnimatePresence>
          </ul>
        )}
      </main>
    </>
  );
}
