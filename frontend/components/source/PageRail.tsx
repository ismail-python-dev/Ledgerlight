"use client";

import { useEffect, useRef, useState } from "react";
import { pageImageUrl } from "@/lib/api";
import styles from "./source.module.css";

const ITEM = 168; // thumbnail height + gap, px
const OVERSCAN = 6;

type Props = { docId: number; pageCount: number; current: number; highlight?: [number, number] | null; onSelect: (page: number) => void };

/** Page thumbnails. Windowed: only thumbnails near the visible area are mounted, so 1000 pages stay smooth. */
export default function PageRail({ docId, pageCount, current, highlight, onSelect }: Props) {
  const box = useRef<HTMLDivElement>(null);
  const [scroll, setScroll] = useState(0);
  const [height, setHeight] = useState(600);
  const [broken, setBroken] = useState<Set<number>>(new Set());

  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const measure = () => setHeight(el.clientHeight || 600);
    measure();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(measure) : null;
    ro?.observe(el);
    return () => ro?.disconnect();
  }, []);

  // keep the current page in view
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const top = (current - 1) * ITEM;
    if (top < el.scrollTop || top + ITEM > el.scrollTop + el.clientHeight) el.scrollTo?.({ top: Math.max(0, top - ITEM), behavior: "smooth" });
  }, [current]);

  const first = Math.max(1, Math.floor(scroll / ITEM) + 1 - OVERSCAN);
  const last = Math.min(pageCount, Math.ceil((scroll + height) / ITEM) + OVERSCAN);
  const pages = Array.from({ length: Math.max(0, last - first + 1) }, (_, i) => first + i);

  return (
    <div ref={box} className={styles.rail} onScroll={(e) => setScroll(e.currentTarget.scrollTop)} aria-label="Pages">
      <div style={{ height: pageCount * ITEM, position: "relative" }}>
        {pages.map((n) => {
          const lit = !!highlight && n >= highlight[0] && n <= highlight[1];
          return (
            <button key={n} type="button" aria-label={`Page ${n}`} aria-current={n === current ? "page" : undefined}
                    data-highlight={lit ? "true" : undefined} onClick={() => onSelect(n)}
                    className={`${styles.thumb} ${n === current ? styles.thumbCurrent : ""} ${lit ? styles.thumbLit : ""}`}
                    style={{ top: (n - 1) * ITEM }}>
              {broken.has(n) ? <span className={styles.thumbMissing} aria-hidden="true" />
                // eslint-disable-next-line @next/next/no-img-element -- authenticated proxy images, not static assets
                : <img src={pageImageUrl(docId, n, 200)} alt="" loading="lazy" decoding="async"
                       onError={() => setBroken((b) => new Set(b).add(n))} />}
              <span>{n}</span>
            </button>
          );
        })}
      </div>
    </div>
  );
}
