import { expect, test } from "@playwright/test";
import { fields, sample } from "./samples";

test("correct a wrong total and watch the check pass", async ({ page }) => {
  const f = fields("synth_pdf_0033.pdf");
  const correct = (Number(f.subtotal) + Number(f.tax)).toFixed(2);

  await page.goto("/");
  await page.locator('input[type="file"]').setInputFiles(sample("synth_pdf_0033.pdf"));
  await page.getByRole("link", { name: /needs your review/i }).click();

  await expect(page.getByRole("heading", { name: f.invoice_number! })).toBeVisible();
  await expect(page.getByRole("list", { name: "Checks that need attention" })).toContainText(`but the total says ${f.total}`);

  await page.getByRole("button", { name: /^Total:/ }).click();
  await page.getByRole("textbox", { name: "Total" }).fill(correct);
  await page.getByRole("textbox", { name: "Total" }).press("Enter");
  await page.getByRole("textbox", { name: "Your name" }).fill("E2E reviewer");
  await page.getByRole("button", { name: "Save and continue" }).click();

  await expect(page.getByText("All checks passed")).toBeVisible();
  await expect(page.getByText("Ready")).toBeVisible();
  await page.getByRole("button", { name: /History/ }).click();
  await expect(page.getByRole("complementary", { name: "Correction history" })).toContainText("E2E reviewer");
});
