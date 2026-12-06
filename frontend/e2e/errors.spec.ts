import fs from "node:fs";
import { expect, test } from "@playwright/test";
import { sample } from "./samples";

test("a password-protected PDF explains itself and offers no pointless retry", async ({ page }) => {
  await page.goto("/");
  await page.locator('input[type="file"]').setInputFiles(sample("corrupt_0006.pdf"));
  const card = page.getByRole("listitem").filter({ hasText: "corrupt_0006.pdf" });
  await expect(card).toContainText("This PDF is password-protected, so it can't be read.");
  await expect(card.getByRole("button", { name: "Try again" })).toHaveCount(0);
});

test("unusual file names upload and display intact", async ({ page }) => {
  const name = "résumé #1 (copy) & co?.pdf";
  await page.goto("/");
  await page.locator('input[type="file"]').setInputFiles({
    name, mimeType: "application/pdf", buffer: fs.readFileSync(sample("synth_pdf_0051.pdf")) });
  const card = page.getByRole("listitem").filter({ hasText: name });
  await expect(card).toContainText(/invoices? found/);
  await page.goto("/documents");
  await expect(page.getByRole("link", { name })).toBeVisible();
});
