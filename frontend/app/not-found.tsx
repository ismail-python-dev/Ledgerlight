import Aurora from "@/components/aurora/Aurora";
import EmptyState from "@/components/common/EmptyState";

export default function NotFound() {
  return (
    <>
      <Aurora variant="calm" />
      <main className="page">
        <EmptyState title="This page doesn't exist" body="The document or invoice may have been removed, or the link is incomplete."
                    action={{ href: "/documents", label: "Go to documents" }} />
      </main>
    </>
  );
}
