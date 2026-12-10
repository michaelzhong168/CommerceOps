import { expect, test } from "@playwright/test";

test("导入经营数据，运行巡检并下载报告", async ({ page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { name: "经营工作台" })).toBeVisible();
  await page.getByRole("link", { name: "导入 CSV" }).click();
  await page.locator("#csv").setInputFiles({
    name: "验收经营数据.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("date,revenue,orders,refunds\n2026-12-04,1000.00,25,10.00\n2026-12-05,700.00,14,25.00\n"),
  });
  await page.getByRole("button", { name: "确认导入" }).click();
  await expect(page.getByText("$1,700.00")).toBeVisible();
  await page.getByRole("link", { name: "新建巡检" }).click();
  await expect(page.getByLabel("数据来源")).toHaveValue(/^[0-9a-f]{64}$/);
  await page.getByRole("button", { name: "运行巡检" }).click();
  await expect(page.getByRole("heading", { name: "执行进度" })).toBeVisible();
  await page.getByRole("link", { name: "打开报告" }).click();
  await expect(page.getByRole("table").getByText("2026-12-05")).toBeVisible();
  await expect(page.getByText("−30.0%")).toBeVisible();
  await expect(page.getByRole("heading", { name: "销售额下降诊断" })).toBeVisible();
  await expect(page.getByText("25 → 14 笔")).toBeVisible();
  await expect(page.getByText("$40.00 → $50.00")).toBeVisible();
  await expect(page.getByText("销售额贡献 −$495.00")).toBeVisible();
  await expect(page.getByText("销售额贡献 +$195.00")).toBeVisible();
  const download = page.waitForEvent("download");
  await page.getByRole("link", { name: "下载 Markdown" }).click();
  expect((await download).suggestedFilename()).toMatch(/^inspection-.*\.md$/);
  await page.reload();
  await expect(page.getByRole("heading", { name: "Amazon US · 经营巡检报告" })).toBeVisible();
});

test("窄屏布局与无效 CSV 反馈", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await page.getByRole("link", { name: "导入 CSV" }).click();
  await page.locator("#csv").setInputFiles({
    name: "invalid.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("invalid,csv\n"),
  });
  await page.getByRole("button", { name: "确认导入" }).click();
  await expect(page.getByText("表头须为 date,revenue,orders,refunds。")).toBeVisible();
  await expect(page.getByRole("heading", { name: "数据导入" })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(390);
});
