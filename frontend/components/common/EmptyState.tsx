import Link from "next/link";
import glass from "@/components/glass/Glass.module.css";
import styles from "./common.module.css";

type Props = { title: string; body?: string; action?: { href: string; label: string } };

/** An empty screen is an invitation to act: say what belongs here and how to get it. */
export default function EmptyState({ title, body, action }: Props) {
  return (
    <div className={`${glass.panel} ${styles.empty}`}>
      <h2>{title}</h2>
      {body && <p>{body}</p>}
      {action && <Link href={action.href} className={glass.primary}>{action.label}</Link>}
    </div>
  );
}
