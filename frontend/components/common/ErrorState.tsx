"use client";

import glass from "@/components/glass/Glass.module.css";
import styles from "./common.module.css";

type Props = { message: string; onRetry?: () => void };

/** Says what went wrong in plain words and offers the one thing to do about it. */
export default function ErrorState({ message, onRetry }: Props) {
  return (
    <div role="alert" className={`${glass.panel} ${styles.error}`}>
      <p>{message}</p>
      {onRetry && <button type="button" className={glass.button} onClick={onRetry}>Try again</button>}
    </div>
  );
}
