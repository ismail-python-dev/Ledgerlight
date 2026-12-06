import styles from "./common.module.css";

export default function Skeleton({ height = 64, count = 1 }: { height?: number; count?: number }) {
  return (
    <div className={styles.skeletons} aria-busy="true" aria-label="Loading">
      {Array.from({ length: count }, (_, i) => <div key={i} className={styles.skeleton} style={{ height }} />)}
    </div>
  );
}
