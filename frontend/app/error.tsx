"use client";

import Aurora from "@/components/aurora/Aurora";
import ErrorState from "@/components/common/ErrorState";

/** Root error boundary: a plain message and a retry, never a blank page. */
export default function Error({ error, reset }: { error: Error & { digest?: string }; reset: () => void }) {
  return (
    <>
      <Aurora variant="calm" />
      <main className="page">
        <h1 className="title">This page couldn&apos;t be shown</h1>
        <div style={{ marginTop: 24 }}>
          <ErrorState message={error.message || "Something unexpected happened."} onRetry={reset} />
        </div>
      </main>
    </>
  );
}
