import fs from "node:fs";
import path from "node:path";

export const SAMPLES = path.resolve(__dirname, "..", "..", "samples");
type Label = { file: string; invoices: { fields: Record<string, string | null> }[] };
const labels: Label[] = JSON.parse(fs.readFileSync(path.join(SAMPLES, "labels.json"), "utf-8"));

export const sample = (name: string) => path.join(SAMPLES, name);
export const fields = (name: string) => labels.find((l) => l.file === name)!.invoices[0].fields;
