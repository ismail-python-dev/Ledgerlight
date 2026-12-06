"use client";

import { useState } from "react";
import glass from "@/components/glass/Glass.module.css";
import type { Filters } from "./filters";
import styles from "./search.module.css";

/** "Add filter" popover: edits a draft and applies it in one go. */
export default function FilterPanel({ value, onApply, onClose }: { value: Filters; onApply: (f: Filters) => void; onClose: () => void }) {
  const [d, setD] = useState<Filters>(value);
  const set = (k: keyof Filters, v: string | boolean) => setD((x) => ({ ...x, [k]: v === "" ? undefined : v }));
  return (
    <form className={`${glass.panel} ${styles.panel}`} aria-label="Filters"
          onSubmit={(e) => { e.preventDefault(); onApply(d); }} onKeyDown={(e) => e.key === "Escape" && onClose()}>
      <label>Supplier contains<input value={d.supplier ?? ""} onChange={(e) => set("supplier", e.target.value)} autoFocus /></label>
      <label>Currency<input value={d.currency ?? ""} maxLength={3} placeholder="GBP" onChange={(e) => set("currency", e.target.value.toUpperCase())} /></label>
      <fieldset>
        <legend>Invoice date</legend>
        <label>Invoice date from<input type="date" value={d.date_from ?? ""} onChange={(e) => set("date_from", e.target.value)} /></label>
        <label>Invoice date to<input type="date" value={d.date_to ?? ""} onChange={(e) => set("date_to", e.target.value)} /></label>
      </fieldset>
      <fieldset>
        <legend>Total</legend>
        <label>Total from<input type="number" min={0} step="0.01" value={d.min_total ?? ""} onChange={(e) => set("min_total", e.target.value)} /></label>
        <label>Total to<input type="number" min={0} step="0.01" value={d.max_total ?? ""} onChange={(e) => set("max_total", e.target.value)} /></label>
      </fieldset>
      <label className={styles.check}>
        <input type="checkbox" checked={!!d.needs_review} onChange={(e) => set("needs_review", e.target.checked)} />
        Only invoices that need review
      </label>
      <div className={styles.panelActions}>
        <button type="submit" className={glass.primary}>Apply filters</button>
        <button type="button" className={glass.button} onClick={onClose}>Cancel</button>
      </div>
    </form>
  );
}
