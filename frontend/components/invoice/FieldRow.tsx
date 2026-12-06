"use client";

import { useEffect, useRef, useState } from "react";
import { ApiError } from "@/lib/api";
import { relativeTime } from "@/lib/text";
import type { Correction } from "@/lib/types";
import ConfidenceArc from "./ConfidenceArc";
import styles from "./invoice.module.css";

/** Thrown by a save handler when the user backed out (e.g. closed the name prompt): not an error. */
export class SaveCancelled extends Error {
  constructor() { super("cancelled"); this.name = "SaveCancelled"; }
}

type Props = {
  name: string;
  label: string;
  value: string | null;
  display?: string;
  confidence?: number;
  corrected?: Correction;
  focused?: boolean;
  tone?: "error" | "review" | null;
  onSave: (value: string | null) => Promise<void>;
};

/** One extracted field: click (or Enter) to edit; Enter saves, Esc cancels; server errors show inline. */
export default function FieldRow({ name, label, value, display, confidence, corrected, focused, tone, onSave }: Props) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(value ?? "");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const shown = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    if (focused && shown.current) {
      shown.current.scrollIntoView?.({ block: "center", behavior: "smooth" });
      shown.current.focus({ preventScroll: true });
    }
  }, [focused]);

  const returnFocus = useRef(false);
  useEffect(() => {
    if (!editing && returnFocus.current) { returnFocus.current = false; shown.current?.focus(); }
  }, [editing]);

  const start = () => { setDraft(value ?? ""); setError(null); setEditing(true); };
  const cancel = () => { returnFocus.current = true; setEditing(false); setError(null); };
  const save = async () => {
    const next = draft.trim() === "" ? null : draft.trim();
    if (next === (value ?? null)) return cancel();
    setSaving(true);
    try {
      await onSave(next);
      returnFocus.current = true;
      setEditing(false);
      setError(null);
    } catch (e) {
      if (e instanceof SaveCancelled) return cancel();
      setError(e instanceof ApiError ? e.detail : "This value couldn't be saved.");
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className={`${styles.field} ${focused ? styles.fieldFocus : ""} ${tone ? styles[`field_${tone}`] : ""}`} data-field={name}>
      {editing ? (
        <div className={styles.editor} data-saving={saving || undefined}>
          <label className={styles.fieldLabel} htmlFor={`f-${name}`}>{label}</label>
          <input id={`f-${name}`} aria-label={label} autoFocus value={draft} disabled={saving}
                 aria-invalid={!!error} aria-describedby={error ? `e-${name}` : undefined}
                 onChange={(e) => setDraft(e.target.value)}
                 onKeyDown={(e) => { if (e.key === "Enter") void save(); if (e.key === "Escape") cancel(); }} />
          <div className={styles.editorActions}>
            <button type="button" onClick={() => void save()} disabled={saving}>{saving ? "Saving…" : "Save"}</button>
            <button type="button" onClick={cancel} disabled={saving}>Cancel</button>
          </div>
          {error && <p id={`e-${name}`} role="alert" className={styles.fieldError}>{error}</p>}
        </div>
      ) : (
        <button ref={shown} type="button" className={styles.fieldShow} onClick={start} aria-label={`${label}: ${display ?? value ?? "not found"}. Edit`}>
          <span className={styles.fieldLabel}>{label}</span>
          <span className={value === null ? styles.fieldEmpty : styles.fieldValue}>{value === null ? "Not found" : display ?? value}</span>
          <span className={styles.fieldSide}>
            {corrected ? <span className={styles.corrected} title={`Corrected by ${corrected.corrected_by}, ${relativeTime(corrected.created_at)}`}>Corrected</span>
              : <ConfidenceArc value={confidence} />}
          </span>
        </button>
      )}
    </div>
  );
}
