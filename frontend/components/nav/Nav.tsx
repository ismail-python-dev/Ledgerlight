"use client";

import { useQuery } from "@tanstack/react-query";
import { motion } from "motion/react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { getJson } from "@/lib/api";
import styles from "./Nav.module.css";

type Stats = { documents: number; invoices: number; needs_review: number; failed: number; processing: number };

const TABS = [
  { href: "/", label: "Upload", match: (p: string) => p === "/" },
  { href: "/documents", label: "Documents", match: (p: string) => p.startsWith("/documents") },
  { href: "/review", label: "Needs review", match: (p: string) => p.startsWith("/review") || p.startsWith("/invoices") },
  { href: "/search", label: "Search", match: (p: string) => p.startsWith("/search") },
];

export default function Nav() {
  const pathname = usePathname();
  const { data } = useQuery({ queryKey: ["stats"], queryFn: () => getJson<Stats>("stats"), refetchInterval: 10_000 });

  return (
    <header className={styles.bar}>
      <Link href="/" className={styles.brand} aria-label="Ledgerlight home">
        <span className={styles.mark} aria-hidden="true" />
        Ledgerlight
      </Link>
      <nav className={styles.tabs} aria-label="Main">
        {TABS.map((t) => {
          const active = t.match(pathname);
          const count = t.href === "/review" ? data?.needs_review : undefined;
          return (
            <Link key={t.href} href={t.href} className={`${styles.tab} ${active ? styles.active : ""}`}
                  aria-current={active ? "page" : undefined}>
              {active && <motion.span layoutId="nav-active" className={styles.highlight}
                                      transition={{ type: "spring", stiffness: 420, damping: 36 }} />}
              <span className={styles.label}>{t.label}</span>
              {count ? <span className={styles.badge} aria-label={`${count} need review`}>{count}</span> : null}
            </Link>
          );
        })}
      </nav>
    </header>
  );
}
