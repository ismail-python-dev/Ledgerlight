import { expect, test } from "@playwright/test";
import { fields, sample } from "./samples";

test("find an invoice by supplier name and open it", async ({ page }) => {
  const f = fields("synth_pdf_0002.pdf");
  await page.goto("/");
  await page.locator('input[type="file"]').setInputFiles(sample("synth_pdf_0002.pdf"));
  await expect(page.getByRole("list", { name: "Uploaded files" })).toContainText(/invoices? found/);

  await page.goto("/search");
  await page.getByRole("searchbox", { name: /search invoices/i }).fill(f.supplier_name!.split(",")[0]);
  await page.getByRole("button", { name: "Exact words" }).click();
  const result = page.getByRole("link", { name: new RegExp(f.invoice_number!) }).first();
  await expect(result).toBeVisible();
  await expect(result.locator("mark").first()).toBeVisible();
  await result.click();
  await expect(page.getByRole("heading", { name: f.invoice_number! })).toBeVisible();
});

test("symbols-only search explains that nothing matched", async ({ page }) => {
  await page.goto("/search");
  await page.getByRole("searchbox", { name: /search invoices/i }).fill("%%%");
  await page.getByRole("button", { name: "Exact words" }).click();
  await expect(page.getByText("No invoices match “%%%”")).toBeVisible();
});
