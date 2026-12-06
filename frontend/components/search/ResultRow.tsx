import Link from "next/link";
import StatusDot from "@/components/common/StatusDot";
import glass from "@/components/glass/Glass.module.css";
import { formatDate, highlightSnippet, money } from "@/lib/text";
import type { SearchHit } from "@/lib/types";
import styles from "./search.module.css";

export default function ResultRow({ hit }: { hit: SearchHit }) {
  const href = hit.invoice_id ? `/invoices/${hit.invoice_id}` : `/documents/${hit.document_id}`;
  return (
    <li>
      <Link href={href} className={`${glass.panel} ${styles.result}`}>
        <div className={styles.resultTop}>
          <h2>{hit.invoice_number ?? (hit.invoice_id ? "Invoice without a number" : hit.filename)}</h2>
          <strong>{money(hit.total, hit.currency)}</strong>
        </div>
        <p className={styles.resultMeta}>
          {hit.supplier_name && <span>{hit.supplier_name}</span>}
          {hit.invoice_date && <span>{formatDate(hit.invoice_date)}</span>}
          <span>{hit.filename}{hit.page_no ? `, page ${hit.page_no}` : ""}</span>
        </p>
        {hit.snippet && (
          <p className={styles.snippet}>
            {highlightSnippet(hit.snippet).map((part, i) => (part.hit ? <mark key={i}>{part.text}</mark> : <span key={i}>{part.text}</span>))}
          </p>
        )}
        {hit.needs_review && (
          <p className={styles.review}><StatusDot tone="review" /> {hit.top_issue ?? "Needs review"}</p>
        )}
      </Link>
    </li>
  );
}
