import styles from "./common.module.css";

const KIND: Record<string, string> = { pdf: "PDF", jpg: "JPG", png: "PNG", tiff: "TIFF", xlsx: "XLSX", xls: "XLS", csv: "CSV" };

/** File type tile; the label is the real type, so it carries information, not decoration. */
export default function FileGlyph({ type }: { type: string }) {
  const sheet = ["xlsx", "xls", "csv"].includes(type);
  return <span className={`${styles.glyph} ${sheet ? styles.glyphSheet : ""}`} aria-hidden="true">{KIND[type] ?? type.toUpperCase()}</span>;
}
