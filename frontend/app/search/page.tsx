"use client";

import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { AnimatePresence, motion } from "motion/react";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import Aurora from "@/components/aurora/Aurora";
import ErrorState from "@/components/common/ErrorState";
import Skeleton from "@/components/common/Skeleton";
import FilterPanel from "@/components/search/FilterPanel";
import ResultRow from "@/components/search/ResultRow";
import { chips, FILTER_KEYS, hasFilters, type Filters } from "@/components/search/filters";
import styles from "@/components/search/search.module.css";
import glass from "@/components/glass/Glass.module.css";
import { search } from "@/lib/api";
import type { SearchMode } from "@/lib/types";

const MODES: { mode: SearchMode; label: string }[] = [
  { mode: "semantic", label: "Meaning" }, { mode: "keyword", label: "Exact words" }, { mode: "hybrid", label: "Both" },
];

function useDebounced<T>(value: T, ms: number): T {
  const [v, setV] = useState(value);
  useEffect(() => { const t = setTimeout(() => setV(value), ms); return () => clearTimeout(t); }, [value, ms]);
  return v;
}

function readFilters(sp: URLSearchParams): Filters {
  const f: Filters = {};
  for (const k of FILTER_KEYS) {
    const v = sp.get(k);
    if (v) (f as Record<string, unknown>)[k] = k === "needs_review" ? v === "true" : v;
  }
  return f;
}

function SearchView() {
  const sp = useSearchParams();
  const router = useRouter();
  const pathname = usePathname();
  const [text, setText] = useState(sp.get("q") ?? "");
  const [mode, setMode] = useState<SearchMode>((sp.get("mode") as SearchMode) || "hybrid");
  const [filters, setFilters] = useState<Filters>(() => readFilters(sp));
  const [panel, setPanel] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  const q = useDebounced(text.trim(), 250);
  const active = q.length > 0 || hasFilters(filters);

  // shareable: the URL mirrors the search
  useEffect(() => {
    const p = new URLSearchParams();
    if (q) p.set("q", q);
    if (mode !== "hybrid") p.set("mode", mode);
    for (const [k, v] of Object.entries(filters)) if (v !== undefined && v !== "" && v !== false) p.set(k, String(v));
    const s = p.toString();
    router.replace(s ? `${pathname}?${s}` : pathname, { scroll: false });
  }, [q, mode, filters, router, pathname]);

  // "/" focuses the search field from anywhere on the page
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "/" && !(e.target as HTMLElement).closest("input, textarea")) { e.preventDefault(); input.current?.focus(); }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const results = useQuery({
    queryKey: ["search", q, mode, filters],
    queryFn: () => search({ q: q || undefined, mode, ...filters, needs_review: filters.needs_review || undefined, limit: 40 }),
    enabled: active,
    placeholderData: keepPreviousData,
  });

  const activeChips = chips(filters);

  return (
    <main className="page">
      <h1 className="title">Search</h1>
      <div className={styles.bar}>
        <div className={`${glass.panel} ${styles.box}`}>
          <svg viewBox="0 0 24 24" aria-hidden="true" className={styles.icon}><circle cx="11" cy="11" r="7" /><path d="m20 20-3.5-3.5" /></svg>
          <input ref={input} type="search" role="searchbox" aria-label="Search invoices" autoFocus value={text}
                 placeholder="Supplier, invoice number, item, or describe what you're looking for" onChange={(e) => setText(e.target.value)} />
          <kbd className={styles.kbd} aria-hidden="true">/</kbd>
        </div>
        <div className={styles.modes} role="group" aria-label="Search by">
          {MODES.map((m) => (
            <button key={m.mode} type="button" aria-pressed={mode === m.mode} onClick={() => setMode(m.mode)} className={styles.mode}>
              {mode === m.mode && <motion.i layoutId="search-mode" className={styles.modeBg} transition={{ duration: 0.25 }} />}
              <span>{m.label}</span>
            </button>
          ))}
        </div>
      </div>

      <div className={styles.filterRow}>
        {activeChips.map((c) => (
          <span key={c.label} className={styles.chip}>
            {c.label}
            <button type="button" aria-label={`Remove filter: ${c.label}`}
                    onClick={() => setFilters((f) => { const n = { ...f }; c.clear.forEach((k) => delete n[k]); return n; })}>×</button>
          </span>
        ))}
        <div className={styles.addWrap}>
          <button type="button" className={glass.button} aria-expanded={panel} onClick={() => setPanel((p) => !p)}>Add filter</button>
          <AnimatePresence>
            {panel && (
              <motion.div initial={{ opacity: 0, y: -6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, y: -6 }} transition={{ duration: 0.2 }}
                          className={styles.panelWrap}>
                <FilterPanel value={filters} onClose={() => setPanel(false)} onApply={(f) => { setFilters(f); setPanel(false); }} />
              </motion.div>
            )}
          </AnimatePresence>
        </div>
      </div>

      <section className={styles.results} aria-live="polite">
        {!active ? (
          <p className={styles.explainer}>
            Search every processed invoice by meaning or by exact words, or narrow down with filters.
            Meaning search finds related wording too: &ldquo;office furniture&rdquo; also finds desks and chairs.
          </p>
        ) : results.isError ? (
          <ErrorState message={results.error.message} onRetry={() => results.refetch()} />
        ) : !results.data ? (
          <Skeleton count={3} height={110} />
        ) : results.data.length === 0 ? (
          <div className={styles.none}>
            <h2>{q ? `No invoices match “${q}”` : "No invoices match these filters"}</h2>
            <ul>
              {mode !== "semantic" && q && <li>Try meaning search, which also finds related words.</li>}
              {activeChips.length > 0 && <li>Remove a filter to widen the search.</li>}
              {q && <li>Check the spelling, or search for part of a name or number.</li>}
            </ul>
          </div>
        ) : (
          <>
            <p className={styles.count}>{results.data.length === 40 ? "Showing the 40 best matches" : `${results.data.length} ${results.data.length === 1 ? "match" : "matches"}`}</p>
            <ol className={styles.list}>{results.data.map((h, i) => <ResultRow key={`${h.document_id}-${h.invoice_id ?? i}`} hit={h} />)}</ol>
          </>
        )}
      </section>
    </main>
  );
}

export default function SearchPage() {
  return (
    <>
      <Aurora variant="calm" />
      {/* useSearchParams needs a Suspense boundary on statically rendered routes */}
      <Suspense fallback={<main className="page"><Skeleton height={60} /></main>}>
        <SearchView />
      </Suspense>
    </>
  );
}
