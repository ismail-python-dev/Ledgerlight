"use client";

import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import StatusDot from "@/components/common/StatusDot";
import glass from "@/components/glass/Glass.module.css";
import PageViewer from "@/components/source/PageViewer";
import SheetTables from "@/components/source/SheetTables";
import { patchInvoice } from "@/lib/api";
import { formatDate, money } from "@/lib/text";
import { FIELD_LABELS, FIELDS, type InvoiceOut, type InvoicePatch } from "@/lib/types";
import FieldRow, { SaveCancelled } from "./FieldRow";
import HistoryDrawer from "./HistoryDrawer";
import IssuesBar from "./IssuesBar";
import LineItems from "./LineItems";
import styles from "./invoice.module.css";

const NAME_KEY = "ledgerlight.name";
const SHEETS = new Set(["xlsx", "xls", "csv"]);
type Pending = { patch: Omit<InvoicePatch, "corrected_by">; resolve: () => void; reject: (e: unknown) => void };

type Props = { invoice: InvoiceOut; pageCount: number; fileType: string; queue?: { prev?: number; next?: number; position?: string } };

export default function InvoiceReview({ invoice, pageCount, fileType, queue }: Props) {
  const qc = useQueryClient();
  const router = useRouter();
  // the page remounts this component per invoice (key), so local state starts from the prop
  const [inv, setInv] = useState(invoice);
  const [page, setPage] = useState(invoice.page_start ?? 1);
  const [focus, setFocus] = useState<string | null>(null);
  const [history, setHistory] = useState(false);
  const [pending, setPending] = useState<Pending | null>(null);
  const [name, setName] = useState("");
  const nameInput = useRef<HTMLInputElement>(null);

  const send = async (patch: Omit<InvoicePatch, "corrected_by">, who: string) => {
    const updated = await patchInvoice(inv.id, { ...patch, corrected_by: who });
    setInv(updated);
    qc.setQueryData(["invoice", inv.id], updated);
    void qc.invalidateQueries({ queryKey: ["stats"] });
    void qc.invalidateQueries({ queryKey: ["document", inv.document_id] });
  };

  // corrections are audited with a name; ask once, remember it on this device
  const save = (patch: Omit<InvoicePatch, "corrected_by">): Promise<void> => {
    const who = localStorage.getItem(NAME_KEY);
    if (who) return send(patch, who);
    return new Promise((resolve, reject) => setPending({ patch, resolve, reject }));
  };
  const confirmName = async () => {
    const who = name.trim();
    if (!who || !pending) return;
    localStorage.setItem(NAME_KEY, who);
    const p = pending;
    setPending(null);
    try { await send(p.patch, who); p.resolve(); } catch (e) { p.reject(e); }
  };
  useEffect(() => { if (pending) nameInput.current?.focus(); }, [pending]);
  const cancelName = () => { pending?.reject(new SaveCancelled()); setPending(null); };
  // keep keyboard focus inside the dialog while it is open; Esc backs out
  const trap = (e: React.KeyboardEvent<HTMLFormElement>) => {
    if (e.key === "Escape") { e.preventDefault(); cancelName(); return; }
    if (e.key !== "Tab") return;
    const items = Array.from(e.currentTarget.querySelectorAll<HTMLElement>("input, button:not([disabled])"));
    if (!items.length) return;
    const first = items[0], last = items[items.length - 1];
    if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
    else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
  };

  const lastCorrection = (f: string) => [...inv.corrections].reverse().find((c) => c.field === f);
  const issueField = new Map(inv.validation_errors.map((e) => [e.field, e.severity === "error" ? "error" as const : "review" as const]));
  const display = (f: string): string | undefined => {
    const v = inv[f as keyof InvoiceOut] as string | null;
    if (v === null) return undefined;
    if (f === "invoice_date") return formatDate(v);
    if (["subtotal", "tax", "total"].includes(f)) return money(v, inv.currency);
    return undefined;
  };

  // J / K move through the review queue
  useEffect(() => {
    if (!queue) return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest("input, textarea")) return;
      if (e.key === "j" && queue.next) router.push(`/invoices/${queue.next}?queue=1`);
      if (e.key === "k" && queue.prev) router.push(`/invoices/${queue.prev}?queue=1`);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [queue, router]);

  const sheet = SHEETS.has(fileType);
  const range: [number, number] = [inv.page_start ?? 1, inv.page_end ?? inv.page_start ?? pageCount];

  return (
    <div className={styles.split}>
      <section className={styles.source} aria-label="Source document">
        {sheet ? <SheetTables docId={inv.document_id} focusSheet={inv.sheet_name} />
          : pageCount > 0 ? <PageViewer docId={inv.document_id} page={page} pageCount={pageCount} onPage={setPage} minPage={range[0]} maxPage={range[1]} />
            : null}
      </section>

      <section className={styles.panel} aria-label="Extracted invoice">
        <header className={styles.head}>
          <div>
            <h1 className={styles.title}>{inv.invoice_number ?? "Invoice without a number"}</h1>
            <p className={styles.sub}>
              From <Link href={`/documents/${inv.document_id}`}>{inv.filename}</Link>
              {sheet ? (inv.sheet_name ? `, sheet ${inv.sheet_name}` : "") : inv.page_start ? `, ${range[0] === range[1] ? `page ${range[0]}` : `pages ${range[0]}–${range[1]}`}` : ""}
            </p>
          </div>
          <div className={styles.headSide}>
            <span className={`${styles.state} ${inv.needs_review ? styles.review : styles.ok}`}>
              <StatusDot tone={inv.needs_review ? "review" : "ok"} /> {inv.needs_review ? "Needs review" : "Ready"}
            </span>
            <button type="button" className={glass.button} onClick={() => setHistory(true)}>
              History{inv.corrections.length ? ` (${inv.corrections.length})` : ""}
            </button>
          </div>
        </header>

        {queue && (
          <nav className={styles.queueNav} aria-label="Review queue">
            {queue.prev ? <Link href={`/invoices/${queue.prev}?queue=1`} className={glass.button}>Previous (K)</Link> : <span />}
            <span className={styles.muted}>{queue.position}</span>
            {queue.next ? <Link href={`/invoices/${queue.next}?queue=1`} className={glass.button}>Next (J)</Link> : <Link href="/review" className={glass.button}>Back to the queue</Link>}
          </nav>
        )}

        <IssuesBar issues={inv.validation_errors} onFocusField={(f) => { setFocus(null); requestAnimationFrame(() => setFocus(f)); }} />

        <div className={`${glass.panel} ${styles.fields}`}>
          {FIELDS.map((f) => (
            <FieldRow key={f} name={f} label={FIELD_LABELS[f]} value={inv[f as keyof InvoiceOut] as string | null} display={display(f)}
                      confidence={inv.field_confidence[f]} corrected={lastCorrection(f)} focused={focus === f} tone={issueField.get(f) ?? null}
                      onSave={(v) => save({ fields: { [f]: v } })} />
          ))}
        </div>

        <LineItems items={inv.line_items} subtotal={inv.subtotal} total={inv.total} currency={inv.currency}
                   focused={focus === "line_items"} onSave={(items) => save({ line_items: items })} />
      </section>

      <HistoryDrawer open={history} corrections={inv.corrections} onClose={() => setHistory(false)} />

      {pending && (
        <div className={styles.scrim} role="presentation">
          <form className={`${glass.panel} ${styles.namePrompt}`} role="dialog" aria-modal="true" aria-labelledby="name-title"
                onKeyDown={trap} onSubmit={(e) => { e.preventDefault(); void confirmName(); }}>
            <h2 id="name-title" className={styles.h2}>Who is making this correction?</h2>
            <p className={styles.muted}>Every change is recorded with a name. It&apos;s remembered on this device.</p>
            <label className={styles.visuallyHidden} htmlFor="corrector">Your name</label>
            <input id="corrector" ref={nameInput} aria-label="Your name" value={name} onChange={(e) => setName(e.target.value)}
                   placeholder="Your name" className={styles.nameInput} maxLength={128} />
            <div className={styles.editorActions}>
              <button type="submit" className={glass.primary} disabled={!name.trim()}>Save and continue</button>
              <button type="button" className={glass.button} onClick={cancelName}>Cancel</button>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}
