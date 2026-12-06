"use client";

import { useState } from "react";
import ErrorState from "@/components/common/ErrorState";
import glass from "@/components/glass/Glass.module.css";
import { pageImageUrl } from "@/lib/api";
import styles from "./source.module.css";

type Props = { docId: number; page: number; pageCount: number; onPage: (page: number) => void; minPage?: number; maxPage?: number };

/** One page at reading size with zoom (1×–3×) and ←/→ between pages. */
export default function PageViewer({ docId, page, pageCount, onPage, minPage = 1, maxPage = pageCount }: Props) {
  const [zoom, setZoom] = useState(1);
  const [loadedSrc, setLoadedSrc] = useState<string | null>(null);
  const [failedSrc, setFailedSrc] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const src = pageImageUrl(docId, page, 1200) + (attempt ? `&retry=${attempt}` : "");
  const failed = failedSrc === src;
  const go = (p: number) => { if (p >= minPage && p <= maxPage) { setZoom(1); onPage(p); } };

  return (
    <div className={`${glass.panel} ${styles.viewer}`} tabIndex={0} aria-label="Page viewer"
         onKeyDown={(e) => {
           if (e.key === "ArrowRight") go(page + 1);
           if (e.key === "ArrowLeft") go(page - 1);
           if (e.key === "+" || e.key === "=") setZoom((z) => Math.min(3, z + 0.5));
           if (e.key === "-") setZoom((z) => Math.max(1, z - 0.5));
         }}>
      <div className={styles.toolbar}>
        <button type="button" className={glass.button} onClick={() => go(page - 1)} disabled={page <= minPage} aria-label="Previous page">‹</button>
        <span className={styles.pageNo}>Page {page} of {pageCount}</span>
        <button type="button" className={glass.button} onClick={() => go(page + 1)} disabled={page >= maxPage} aria-label="Next page">›</button>
        <span className={styles.spacer} />
        <button type="button" className={glass.button} onClick={() => setZoom((z) => Math.max(1, z - 0.5))} disabled={zoom <= 1} aria-label="Zoom out">−</button>
        <span className={styles.pageNo}>{Math.round(zoom * 100)}%</span>
        <button type="button" className={glass.button} onClick={() => setZoom((z) => Math.min(3, z + 0.5))} disabled={zoom >= 3} aria-label="Zoom in">+</button>
      </div>
      <div className={styles.canvas}>
        {failed ? (
          <ErrorState message="This page couldn't be shown. The page image could not be loaded."
                      onRetry={() => { setFailedSrc(null); setAttempt((n) => n + 1); }} />
        ) : (
          <>
            {loadedSrc !== src && <div className={styles.loading} aria-hidden="true" />}
            {/* eslint-disable-next-line @next/next/no-img-element -- authenticated proxy images, not static assets */}
            <img key={src} src={src} alt={`Page ${page} of ${pageCount}`} onLoad={() => setLoadedSrc(src)}
                 onError={() => setFailedSrc(src)} style={{ width: `${zoom * 100}%` }} className={styles.pageImg} />
          </>
        )}
      </div>
    </div>
  );
}
