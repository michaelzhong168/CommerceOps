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

test("Seller Central 日报在报告中使用订单项口径", async ({ page }) => {
  await page.goto("/#data");
  await page.locator("#csv").setInputFiles({
    name: "BusinessReport.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(
      "Date,Ordered Product Sales,Total Order Items,Units Refunded\n" +
      '12/4/2026,"$2,000.00","1,000",10\n12/5/2026,"$1,400.00",700,12\n',
    ),
  });
  await page.getByRole("button", { name: "确认导入" }).click();
  await expect(page.getByText("$3,400.00")).toBeVisible();
  await expect(page.getByText("来源未提供退款金额")).toBeVisible();
  await expect(page.getByText("1,700", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "新建巡检" }).click();
  await page.getByRole("button", { name: "运行巡检" }).click();
  await page.getByRole("link", { name: "打开报告" }).click();
  await expect(page.getByText("1,000 → 700 项")).toBeVisible();
  await expect(page.getByText("每订单项销售额", { exact: true })).toBeVisible();
  await expect(page.getByText("销售额贡献 −$600.00")).toBeVisible();
});

test("知识库检索、核对原文并移除索引", async ({ page }) => {
  await page.goto("/#knowledge/sample");
  await page.getByLabel("选择资料").setInputFiles({
    name: "库存应急流程.md",
    mimeType: "text/markdown",
    buffer: Buffer.from("# 断货处理\n核对可售库存和在途补货。\n"),
  });
  await page.getByRole("button", { name: "导入并索引" }).click();
  await expect(page.getByText("资料已导入。")).toBeVisible();
  await page.getByRole("searchbox", { name: "检索关键词" }).fill("在途补货");
  await page.getByRole("button", { name: "检索", exact: true }).click();
  await expect(page.getByText("找到 1 个片段。")).toBeVisible();
  await page.getByRole("button", { name: /库存应急流程\.md.*第 1–2 行/ }).click();
  const source = page.getByRole("dialog", { name: "库存应急流程.md" });
  await expect(source.getByText("核对可售库存和在途补货。", { exact: false })).toBeVisible();
  await source.getByRole("button", { name: "关闭" }).click();
  await page.getByRole("button", { name: "移除", exact: true }).click();
  await page.getByRole("dialog", { name: "移除资料" }).getByRole("button", { name: "移除" }).click();
  await expect(page.getByText("资料已移除。")).toBeVisible();
  await expect(page.getByText("没有匹配的资料。")).toBeVisible();
});
