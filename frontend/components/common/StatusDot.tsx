import styles from "./common.module.css";

export type Tone = "ok" | "review" | "error" | "working" | "idle";

/** A small coloured dot; always paired with words by the caller (colour is never the only signal). */
export default function StatusDot({ tone, pulse = false }: { tone: Tone; pulse?: boolean }) {
  return <span aria-hidden="true" className={`${styles.dot} ${styles[tone]} ${pulse ? styles.pulse : ""}`} />;
}
