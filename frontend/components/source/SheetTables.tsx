"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import ErrorState from "@/components/common/ErrorState";
import Skeleton from "@/components/common/Skeleton";
import glass from "@/components/glass/Glass.module.css";
import { tables } from "@/lib/api";
import styles from "./source.module.css";

const MAX_ROWS = 500;

/** The spreadsheet as it was read: one tab per sheet, header row as detected by the parser. */
export default function SheetTables({ docId, focusSheet }: { docId: number; focusSheet?: string | null }) {
  const q = useQuery({ queryKey: ["tables", docId], queryFn: () => tables(docId), staleTime: Infinity });
  const [picked, setPicked] = useState<string | null>(null);
  if (q.isError) return <ErrorState message={q.error.message} onRetry={() => q.refetch()} />;
  if (!q.data) return <Skeleton height={320} />;
  const sheet = q.data.find((t) => t.sheet === (picked ?? focusSheet)) ?? q.data[0];
  if (!sheet) return null;

  return (
    <div className={`${glass.panel} ${styles.sheets}`}>
      {q.data.length > 1 && (
        <div className={styles.tabs} role="tablist" aria-label="Sheets">
          {q.data.map((t) => (
            <button key={t.sheet} type="button" role="tab" aria-selected={t.sheet === sheet.sheet}
                    className={styles.tab} onClick={() => setPicked(t.sheet)}>{t.sheet}</button>
          ))}
        </div>
      )}
      <div className={styles.tableWrap}>
        <table className={styles.table}>
          <thead><tr>{sheet.header.map((h, i) => <th key={i} scope="col">{h}</th>)}</tr></thead>
          <tbody>
            {sheet.rows.slice(0, MAX_ROWS).map((r, i) => (
              <tr key={i}>{r.map((c, j) => <td key={j}>{c}</td>)}</tr>
            ))}
          </tbody>
        </table>
      </div>
      {sheet.rows.length > MAX_ROWS && <p className={styles.note}>Showing the first {MAX_ROWS} of {sheet.rows.length} rows.</p>}
    </div>
  );
}
