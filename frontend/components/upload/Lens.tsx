"use client";

import { useEffect, useRef } from "react";
import styles from "./Lens.module.css";

export const ACCEPT = ".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv";

type Props = { onFiles: (files: File[]) => void; dragging: boolean; compact?: boolean };

/** The liquid-glass drop zone: a real button that opens the file picker, tilting toward the pointer. */
export default function Lens({ onFiles, dragging, compact = false }: Props) {
  const input = useRef<HTMLInputElement>(null);
  const lens = useRef<HTMLButtonElement>(null);
  const reduced = useRef(false);

  useEffect(() => {
    reduced.current = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  }, []);

  const onPointerMove = (e: React.PointerEvent<HTMLButtonElement>) => {
    if (reduced.current || compact) return;
    const el = e.currentTarget;
    const r = el.getBoundingClientRect();
    const x = (e.clientX - r.left) / (r.width || 1);
    const y = (e.clientY - r.top) / (r.height || 1);
    el.style.transform = `rotateY(${(x - 0.5) * 12}deg) rotateX(${(0.5 - y) * 12}deg)`;
    el.style.setProperty("--lx", `${x * 100}%`);
    el.style.setProperty("--ly", `${y * 100}%`);
  };
  const onPointerLeave = () => {
    if (lens.current) lens.current.style.transform = "";
  };

  return (
    <div className={`${styles.wrap} ${compact ? styles.compact : ""} ${dragging ? styles.dragging : ""}`}>
      {!compact && <><span className={styles.ring} /><span className={`${styles.ring} ${styles.r2}`} /><span className={`${styles.ring} ${styles.r3}`} /></>}
      <button
        ref={lens}
        type="button"
        className={styles.lens}
        onClick={() => input.current?.click()}
        onPointerMove={onPointerMove}
        onPointerLeave={onPointerLeave}
        aria-describedby="lens-help"
      >
        <span className={styles.content}>
          <span className={styles.glyph} aria-hidden="true">
            <svg viewBox="0 0 24 24" fill="none" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round">
              <path d="M12 16V4M7 9l5-5 5 5" /><path d="M4 16v3a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-3" />
            </svg>
          </span>
          <strong>{dragging ? "Release to upload" : compact ? "Add more files" : "Drop files here"}</strong>
          {!compact && <small id="lens-help">or click to choose files</small>}
        </span>
      </button>
      <input
        ref={input}
        type="file"
        multiple
        accept={ACCEPT}
        hidden
        onChange={(e) => {
          onFiles(Array.from(e.target.files ?? []));
          e.target.value = "";
        }}
      />
    </div>
  );
}
