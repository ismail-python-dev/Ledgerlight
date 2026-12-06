import type { JobOut } from "@/lib/types";
import styles from "./source.module.css";

export type TimelineRow = { label: string; seconds: number | null; problems: string[]; running: boolean };

const plural = (n: number, one: string, many: string) => `${n} ${n === 1 ? one : many}`;
const FAILED = new Set(["failed", "dead"]);

/** The current run's processing steps (earlier runs, before a reprocess, are left out). */
export function summarizeJobs(jobs: JobOut[]): TimelineRow[] {
  const start = Math.max(0, ...jobs.filter((j) => j.stage === "ingest").map((j) => j.id));
  const run = jobs.filter((j) => j.id >= start);
  const group = (pick: (j: JobOut) => boolean) => run.filter(pick);
  const span = (js: JobOut[]): number | null => {
    const s = js.map((j) => j.started_at).filter(Boolean).map((t) => Date.parse(t!));
    const f = js.map((j) => j.finished_at).filter(Boolean).map((t) => Date.parse(t!));
    return s.length && f.length ? Math.max(0, Math.round((Math.max(...f) - Math.min(...s)) / 1000)) : null;
  };
  const rows: TimelineRow[] = [];
  const add = (js: JobOut[], done: string, doing: string, problem: (j: JobOut) => string) => {
    if (!js.length) return;
    const running = js.some((j) => j.status === "running" || j.status === "queued");
    rows.push({ label: running ? doing : done, seconds: running ? null : span(js), running,
                problems: js.filter((j) => FAILED.has(j.status)).map(problem) });
  };
  const pages = group((j) => j.stage === "page");
  const invoices = group((j) => j.stage === "extract" && j.page_no !== null);
  add(group((j) => j.stage === "ingest"), "Opened the file", "Opening the file", (j) => j.error ?? "The file couldn't be opened");
  add(pages, `Read ${plural(new Set(pages.map((j) => j.page_no)).size, "page", "pages")}`, "Reading pages",
      (j) => `Page ${j.page_no} couldn't be read`);
  add(invoices, `Extracted ${plural(invoices.length, "invoice", "invoices")}`, "Extracting invoices",
      (j) => `The invoice starting on page ${j.page_no} couldn't be extracted`);
  add(group((j) => j.stage === "finalize"), "Checked totals and duplicates", "Checking totals and duplicates",
      (j) => j.error ?? "Checks couldn't run");
  add(group((j) => j.stage === "index"), "Prepared for search", "Preparing for search", () => "Search indexing failed");
  return rows;
}

export default function Timeline({ jobs }: { jobs: JobOut[] }) {
  const rows = summarizeJobs(jobs);
  if (!rows.length) return null;
  return (
    <ol className={styles.timeline} aria-label="Processing steps">
      {rows.map((r) => (
        <li key={r.label} className={r.problems.length ? styles.stepProblem : r.running ? styles.stepRunning : ""}>
          <span>{r.label}</span>
          {r.seconds !== null && <small>{r.seconds < 1 ? "under a second" : `${r.seconds} s`}</small>}
          {r.problems.map((p) => <em key={p}>{p}</em>)}
        </li>
      ))}
    </ol>
  );
}
