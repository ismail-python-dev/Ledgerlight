"use client";

import { useState } from "react";
import glass from "@/components/glass/Glass.module.css";
import { ApiError } from "@/lib/api";
import { money } from "@/lib/text";
import type { LineItem } from "@/lib/types";
import styles from "./invoice.module.css";

type Row = { description: string; quantity: string; unit_price: string; amount: string };
const COLS: { key: keyof Row; label: string; numeric: boolean }[] = [
  { key: "description", label: "Description", numeric: false }, { key: "quantity", label: "Quantity", numeric: true },
  { key: "unit_price", label: "Unit price", numeric: true }, { key: "amount", label: "Amount", numeric: true },
];
const toRow = (li: LineItem): Row => ({ description: li.description ?? "", quantity: li.quantity ?? "", unit_price: li.unit_price ?? "", amount: li.amount ?? "" });
const fromRow = (r: Row): LineItem => ({ description: r.description.trim() || null, quantity: r.quantity.trim() || null,
  unit_price: r.unit_price.trim() || null, amount: r.amount.trim() || null });
const qty = (s: string | null) => (s === null ? "—" : String(Number(s)));

type Props = { items: LineItem[]; subtotal: string | null; total: string | null; currency: string | null; focused?: boolean;
  onSave: (items: LineItem[]) => Promise<void> };

function sumSentence(items: LineItem[], subtotal: string | null, total: string | null, currency: string | null) {
  if (items.length === 0) return { text: "No line items were found.", tone: "" };
  if (items.some((i) => i.amount === null)) return { text: "Some lines have no amount, so they can't be added up.", tone: "" };
  const sum = items.reduce((s, i) => s + Number(i.amount), 0);
  const target = subtotal ?? total;
  const name = subtotal !== null ? "subtotal" : "total";
  const shown = money(sum.toFixed(2), currency);
  if (target === null) return { text: `Lines add up to ${shown}`, tone: "" };
  if (Math.abs(sum - Number(target)) <= 0.02) return { text: `Lines add up to ${shown}, matching the ${name}`, tone: "ok" };
  if (subtotal !== null && total !== null && Math.abs(sum - Number(total)) <= 0.02) return { text: `Lines add up to ${shown}, matching the total`, tone: "ok" };
  return { text: `Lines add up to ${shown}, but the ${name} is ${money(target, currency)}`, tone: "review" };
}

export default function LineItems({ items, subtotal, total, currency, focused, onSave }: Props) {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const sentence = sumSentence(items, subtotal, total, currency);

  const save = async () => {
    if (!rows) return;
    setSaving(true);
    setError(null);
    try {
      await onSave(rows.map(fromRow).filter((r) => r.description || r.amount || r.quantity || r.unit_price));
      setRows(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.detail : "The line items couldn't be saved.");
    } finally {
      setSaving(false);
    }
  };
  const set = (i: number, key: keyof Row, v: string) => setRows((rs) => rs!.map((r, n) => (n === i ? { ...r, [key]: v } : r)));

  return (
    <section className={`${glass.panel} ${styles.lines} ${focused ? styles.fieldFocus : ""}`} aria-label="Line items" data-field="line_items">
      <div className={styles.linesHead}>
        <h2 className={styles.h2}>Line items</h2>
        {rows === null
          ? <button type="button" className={glass.button} onClick={() => setRows(items.map(toRow))}>Edit line items</button>
          : <div className={styles.editorActions}>
              <button type="button" className={glass.primary} onClick={() => void save()} disabled={saving}>{saving ? "Saving…" : "Save line items"}</button>
              <button type="button" className={glass.button} onClick={() => { setRows(null); setError(null); }} disabled={saving}>Cancel</button>
            </div>}
      </div>
      <div className={styles.tableWrap}>
        <table className={styles.table}>
          <thead><tr>{COLS.map((c) => <th key={c.key} scope="col" className={c.numeric ? styles.num : ""}>{c.label}</th>)}{rows && <th />}</tr></thead>
          <tbody>
            {rows === null
              ? items.map((li, i) => (
                  <tr key={i}>
                    <td>{li.description ?? "—"}</td><td className={styles.num}>{qty(li.quantity)}</td>
                    <td className={styles.num}>{li.unit_price === null ? "—" : money(li.unit_price, currency)}</td>
                    <td className={styles.num}>{money(li.amount, currency)}</td>
                  </tr>))
              : rows.map((r, i) => (
                  <tr key={i}>
                    {COLS.map((c) => (
                      <td key={c.key} className={c.numeric ? styles.num : ""}>
                        <input aria-label={c.label} value={r[c.key]} inputMode={c.numeric ? "decimal" : undefined}
                               onChange={(e) => set(i, c.key, e.target.value)} className={styles.cellInput} />
                      </td>))}
                    <td><button type="button" aria-label="Remove line" className={styles.remove}
                                onClick={() => setRows((rs) => rs!.filter((_, n) => n !== i))}>×</button></td>
                  </tr>))}
          </tbody>
        </table>
      </div>
      {rows && <button type="button" className={styles.addLine}
                       onClick={() => setRows((rs) => [...rs!, { description: "", quantity: "", unit_price: "", amount: "" }])}>Add a line</button>}
      {error && <p role="alert" className={styles.fieldError}>{error}</p>}
      <p className={`${styles.sum} ${sentence.tone ? styles[sentence.tone] : ""}`}>{sentence.text}</p>
    </section>
  );
}
