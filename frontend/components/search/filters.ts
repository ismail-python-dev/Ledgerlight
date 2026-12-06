import { formatDate } from "@/lib/text";

export type Filters = {
  supplier?: string; currency?: string; date_from?: string; date_to?: string;
  min_total?: string; max_total?: string; needs_review?: boolean;
};
export const FILTER_KEYS: (keyof Filters)[] = ["supplier", "currency", "date_from", "date_to", "min_total", "max_total", "needs_review"];

export type Chip = { label: string; clear: (keyof Filters)[] };

/** Active filters as readable, removable chips. */
export function chips(f: Filters): Chip[] {
  const out: Chip[] = [];
  if (f.supplier) out.push({ label: `Supplier contains “${f.supplier}”`, clear: ["supplier"] });
  if (f.currency) out.push({ label: `Currency ${f.currency.toUpperCase()}`, clear: ["currency"] });
  if (f.date_from && f.date_to) out.push({ label: `Invoice date between ${formatDate(f.date_from)} and ${formatDate(f.date_to)}`, clear: ["date_from", "date_to"] });
  else if (f.date_from) out.push({ label: `Invoice date from ${formatDate(f.date_from)}`, clear: ["date_from"] });
  else if (f.date_to) out.push({ label: `Invoice date until ${formatDate(f.date_to)}`, clear: ["date_to"] });
  if (f.min_total && f.max_total) out.push({ label: `Total between ${f.min_total} and ${f.max_total}`, clear: ["min_total", "max_total"] });
  else if (f.min_total) out.push({ label: `Total at least ${f.min_total}`, clear: ["min_total"] });
  else if (f.max_total) out.push({ label: `Total up to ${f.max_total}`, clear: ["max_total"] });
  if (f.needs_review) out.push({ label: "Needs review only", clear: ["needs_review"] });
  return out;
}

export const hasFilters = (f: Filters) => chips(f).length > 0;
