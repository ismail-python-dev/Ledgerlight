"use client";

import { useEffect, useRef } from "react";
import styles from "./Aurora.module.css";

type Props = {
  /** vivid: the upload screen; calm: data screens (lower intensity so content stays readable) */
  variant?: "vivid" | "calm";
  /** viewport point the colours flow toward (drag-over on the upload lens) */
  gatherTo?: { x: number; y: number } | null;
};

/** The drifting aurora behind every page, with film grain and (vivid only) a cursor-following light. */
export default function Aurora({ variant = "calm", gatherTo = null }: Props) {
  const ref = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = ref.current;
    if (!el || variant !== "vivid") return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    let frame = 0;
    const onMove = (e: PointerEvent) => {
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => {
        el.style.setProperty("--mx", `${e.clientX}px`);
        el.style.setProperty("--my", `${e.clientY}px`);
      });
    };
    window.addEventListener("pointermove", onMove, { passive: true });
    return () => {
      window.removeEventListener("pointermove", onMove);
      cancelAnimationFrame(frame);
    };
  }, [variant]);

  const gather = gatherTo
    ? ({ "--gx": `${gatherTo.x}px`, "--gy": `${gatherTo.y}px` } as React.CSSProperties)
    : undefined;

  return (
    <div
      ref={ref}
      aria-hidden="true"
      className={`${styles.aurora} ${styles[variant]} ${gatherTo ? styles.gather : ""}`}
      style={gather}
    >
      <div className={styles.field}>
        <span className={`${styles.blob} ${styles.b1}`} />
        <span className={`${styles.blob} ${styles.b2}`} />
        <span className={`${styles.blob} ${styles.b3}`} />
        <span className={`${styles.blob} ${styles.b4}`} />
      </div>
      <div className={styles.grain} />
      {variant === "vivid" && <div className={styles.spot} />}
    </div>
  );
}
