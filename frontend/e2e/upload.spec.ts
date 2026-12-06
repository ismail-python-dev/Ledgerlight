import { expect, test } from "@playwright/test";
import { sample } from "./samples";

test("upload a PDF, an image and a spreadsheet and see each result", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: /drop the paperwork/i })).toBeVisible();
  await page.locator('input[type="file"]').setInputFiles([
    sample("synth_pdf_0002.pdf"), sample("image_sample.png"), sample("synth_csv_0001.csv"),
  ]);
  await expect(page.getByRole("heading", { name: /(Uploading|Reading) your documents/ })).toBeVisible();
  const cards = page.getByRole("list", { name: "Uploaded files" }).getByRole("listitem");
  await expect(cards).toHaveCount(3);
  for (const name of ["synth_pdf_0002.pdf", "image_sample.png", "synth_csv_0001.csv"]) {
    const card = cards.filter({ hasText: name });
    await expect(card).toContainText(/invoices? found/);
  }
  await expect(cards.filter({ hasText: "synth_csv_0001.csv" })).toContainText("32 invoices found");
});
