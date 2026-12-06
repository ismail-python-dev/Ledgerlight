import styles from "./invoice.module.css";

/** How sure the extraction was about a field (1.0 after a manual correction). */
export default function ConfidenceArc({ value }: { value: number | undefined }) {
  if (value === undefined) return null;
  const v = Math.max(0, Math.min(1, value));
  const pct = Math.round(v * 100);
  const r = 9;
  const c = 2 * Math.PI * r;
  const tone = v >= 0.8 ? "#38b98a" : v >= 0.6 ? "#7a8cff" : "#e0a23b";
  return (
    <svg className={styles.arc} viewBox="0 0 24 24" role="img" aria-label={`Confidence ${pct}%`}>
      <title>{`Confidence ${pct}%`}</title>
      <circle cx="12" cy="12" r={r} fill="none" stroke="rgba(140,150,200,.25)" strokeWidth="3" />
      <circle cx="12" cy="12" r={r} fill="none" stroke={tone} strokeWidth="3" strokeLinecap="round"
              strokeDasharray={`${c * v} ${c}`} transform="rotate(-90 12 12)" className={styles.arcFill} />
    </svg>
  );
}
