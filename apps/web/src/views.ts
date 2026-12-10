import { api, type Dataset, type DatasetDetails, type Finding, type Metrics, type Report, type Task } from "./api.js";
import { money, number, salesChart } from "./chart.js";
import { icon } from "./icons.js";

export const pages = {
  home: "经营工作台",
  tasks: "巡检任务",
  reports: "巡检报告",
  data: "数据导入",
  knowledge: "知识库",
};

export type Page = keyof typeof pages;

const statusNames = { queued: "排队中", running: "执行中", succeeded: "已完成", failed: "失败" };

const escaping: Record<string, string> = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const escape = (value: string) => value.replace(/[&<>"']/g, char => escaping[char]!);

function button(href: string, label: string, glyph: Parameters<typeof icon>[0], appearance = "") {
  return `<a class="button ${appearance}" href="${href}">${icon(glyph)}${label}</a>`;
}

export function heading(title: string, subtitle: string, actions = "") {
  return `<div class="pagehead"><div><h1>${title}</h1><p>${subtitle}</p></div>
    <div class="actions">${actions}</div></div>`;
}

export function navigation(page: Page) {
  return `<div class="nav-label">运营空间</div>${Object.entries(pages).map(([key, title]) =>
    `<a href="#${key}" ${key === page ? 'aria-current="page"' : ""}>${icon(key as Page)}${title}</a>`).join("")}`;
}

function datasetOptions(datasets: Dataset[], current: string) {
  return datasets.map(item => `<option value="${escape(item.id)}" ${item.id === current ? "selected" : ""}>
    ${escape(item.name)}${item.source === "sample" ? "（合成）" : ""}
  </option>`).join("");
}

export function datasetSelect(datasets: Dataset[], current: string) {
  return `<label class="select-dataset"><span class="sr-only">当前数据集</span>
    ${icon("calendar")}<select id="dataset-select">${datasetOptions(datasets, current)}</select></label>`;
}

function range(dataset: Dataset) {
  return `${escape(dataset.date_from)} 至 ${escape(dataset.date_to)} · ${dataset.day_count} 天`;
}

export function datasetSource(dataset: Dataset) {
  if (dataset.format === "amazon_sales_traffic") return "Seller Central";
  return dataset.source === "sample" ? "合成样例" : "本地 CSV";
}

function metricCards(metrics: Metrics, dataset: Dataset) {
  const period = `${dataset.day_count} 日累计`;
  const rate = metrics.refund_rate_bps;
  const amazon = dataset.format === "amazon_sales_traffic";
  const count = amazon ? metrics.order_items : metrics.orders;
  const values = [
    ["revenue", amazon ? "订购商品销售额" : "销售额", money(metrics.revenue_cents), period + " · USD"],
    ["orders", amazon ? "订单项数" : "订单", count === null ? "—" : number.format(count),
      `${period} · ${amazon ? "项" : "笔"}`],
    ["refunds", "退款额", metrics.refund_cents === null ? "—" : money(metrics.refund_cents),
      amazon ? "来源未提供退款金额" : period + " · USD"],
    ["rate", "退款金额率", rate === null ? "—" : `${(rate / 100).toFixed(2)}%`, "退款额 ÷ 销售额"],
  ] as const;
  return `<section class="metrics" aria-label="经营指标">${values.map(([glyph, label, value, note]) =>
    `<article class="metric"><div><span class="metric-icon">${icon(glyph, 16)}</span>${label}</div>
    <strong>${value}</strong><small>${note}</small></article>`).join("")}</section>`;
}

const heroGraphic = `<svg class="hero-graphic" viewBox="0 0 330 196" fill="none" aria-hidden="true">
  <circle cx="190" cy="98" r="82" fill="#e1d5ff"/>
  <ellipse cx="183" cy="99" rx="122" ry="46" transform="rotate(-24 183 99)" stroke="#b8a4f3"/>
  <ellipse cx="183" cy="99" rx="138" ry="58" transform="rotate(-24 183 99)" stroke="#cebbf8"/>
  <rect x="93" y="44" width="168" height="110" rx="14" fill="#faf7ff" stroke="#c9b5f8"/>
  <path d="M112 128h130m-130-26h130M112 76h130" stroke="#e4dbf8"/>
  <path d="m113 126 27-13 20 5 28-27 20 7 31-32" stroke="#7352dd" stroke-width="3.5" stroke-linejoin="round" stroke-linecap="round"/>
  <circle cx="239" cy="66" r="5" fill="#7352dd"/>
  <circle cx="65" cy="139" r="6" fill="#9c81f0"/>
  <circle cx="275" cy="48" r="4" fill="#9c81f0"/>
  <path d="M291 93v18m-9-9h18M76 42v12m-6-6h12" stroke="#9f84ef" stroke-width="2" stroke-linecap="round"/>
</svg>`;

const status = (task: Task) => `<span class="badge ${task.status}">${statusNames[task.status]}</span>`;
const time = new Intl.DateTimeFormat("zh-CN", { dateStyle: "medium", timeStyle: "short" });

function taskRows(tasks: Task[], page: "tasks" | "reports") {
  if (!tasks.length) {
    return `<div class="empty"><span class="metric-icon">${icon(page)}</span><strong>${page === "tasks" ? "还没有巡检任务" : "还没有巡检报告"}</strong>
      <p>${page === "tasks" ? "运行巡检后可在这里查看进度。" : "完成一次经营巡检后，报告会出现在这里。"}</p></div>`;
  }
  return tasks.map(task => `<a class="task-row" href="#${page}/${encodeURIComponent(task.id)}">
    <span class="metric-icon">${icon(page)}</span>
    <span class="task-meta"><strong>${page === "tasks" ? "Amazon US · 经营巡检" : "Amazon US · 经营巡检报告"}</strong>
    <small>${escape(task.dataset_name)} · ${time.format(new Date(task.created_at))}</small></span>${status(task)}${icon("arrow", 15)}</a>`).join("");
}

export function dashboard(details: DatasetDetails, datasets: Dataset[], tasks: Task[]) {
  const { dataset, days, metrics } = details;
  return `${heading("经营工作台", "查看经营表现，发起巡检并追踪结果。",
    button("#data", "导入 CSV", "data") + button("#tasks", "新建巡检", "plus", "primary"))}
    <section class="hero">
      <div class="hero-copy"><div class="hero-label">${icon("spark", 17)} 经营巡检 Agent</div>
      <h2>今天的店铺经营怎么样？</h2><p>汇总每日经营数据，定位值得复查的日期。</p>
      ${button("#tasks", "开始经营巡检", "arrow", "hero-button")}</div>${heroGraphic}
    </section>
    <div class="data-bar"><div><strong>经营指标</strong><p>${range(dataset)}</p></div>${datasetSelect(datasets, dataset.id)}</div>
    ${metricCards(metrics, dataset)}
    <div class="panels">
      <section class="panel"><div class="panel-head"><div><h2>销售趋势</h2><p>${dataset.format === "amazon_sales_traffic" ? "每日订购商品销售额" : "每日销售额"} · USD</p></div>
      <span class="badge">${datasetSource(dataset)}</span></div>
      <div class="plot">${salesChart(days)}</div></section>
      <section class="panel"><div class="panel-head"><div><h2>最近任务</h2><p>巡检进度与交付物</p></div>
      <a class="text-link" href="#tasks">查看任务 ${icon("arrow", 14)}</a></div>${taskRows(tasks.slice(0, 3), "tasks")}</section>
    </div>`;
}

export function dataImport(datasets: Dataset[]) {
  return `${heading("数据导入", "上传 Amazon US 每日经营汇总。")}
    <div class="panels">
      <section class="panel"><div class="panel-head"><div><h2>选择经营数据</h2><p>支持 Seller Central 美国站英文按日报表和自定义日汇总。</p></div>
      <a class="text-link" href="/api/v1/sample.csv" download>下载 CSV 样例 ${icon("download", 16)}</a></div>
      <p>在 Seller Central 的 Business Reports → By Date 中，按日下载 Sales and Traffic 或 Detail Page Sales and Traffic CSV。</p>
      <div class="syntax"><code>Date,Ordered Product Sales,Total Order Items</code><code>date,revenue,orders,refunds</code></div>
      <form id="import-form"><label class="upload" for="csv"><span class="metric-icon">${icon("data")}</span>
      <strong>选择 CSV 文件</strong><small>UTF-8 · 不超过 2 MiB · 金额以美元计</small>
      <input id="csv" name="csv" type="file" accept=".csv,text/csv" required></label>
      <div class="form-actions"><button class="button primary" type="submit">${icon("data")} 确认导入</button></div>
      <p class="form-message" id="import-state" role="status"></p></form></section>
      <section class="panel"><div class="panel-head"><div><h2>工作区数据集</h2><p>从工作台可切换数据集。</p></div></div>
      ${datasets.map(dataset => `<a class="task-row" href="#home/${escape(dataset.id)}"><span class="metric-icon">${icon("data")}</span>
      <span class="task-meta"><strong>${escape(dataset.name)}</strong><small>${range(dataset)}</small></span>
      <span class="badge">${datasetSource(dataset)}</span></a>`).join("")}</section>
    </div>`;
}

export function taskProgress(task: Task): string {
  const steps = ["读取并校验经营数据", "汇总指标并检查波动", "生成经营巡检报告"];
  return `<div class="panel-head"><div><h2>执行进度</h2><p>${escape(task.dataset_name)}</p></div>${status(task)}</div>
    <ol class="steps">${steps.map((step, index) => {
      const complete = index < task.completed_steps;
      const active = index === task.completed_steps && task.status === "running";
      return `<li><span class="step-icon ${complete ? "done" : ""}">${complete ? icon("check", 15) : index + 1}</span>
      <span>${step}</span><small>${complete ? "完成" : active ? "执行中" : "等待"}</small></li>`;
    }).join("")}</ol>
    ${task.error ? `<p class="form-error" role="alert">${escape(task.error)}</p>` : ""}
    ${task.status === "failed" ? `<button class="button primary" data-retry="${escape(task.dataset_id)}">使用相同数据重试</button>` : ""}
    ${task.status === "succeeded" ? button(`#reports/${encodeURIComponent(task.id)}`, "打开报告", "arrow", "primary") : ""}`;
}

export function tasksView(datasets: Dataset[], selected: string, tasks: Task[], task: Task | null) {
  return `${heading("巡检任务", "选择数据集、运行巡检，并查看每一步的结果。")}
    <div class="panels">
      <div class="stack"><section class="panel">
      <div class="panel-head"><div><h2>新建经营巡检</h2><p>分析每日经营指标，检查相邻日期的销售额下降。</p></div></div>
      <form id="task-form"><label class="field">数据来源<select id="dataset-select" name="dataset" required>
      ${datasetOptions(datasets, selected)}</select></label>
      <div class="form-actions"><button class="button primary" type="submit">${icon("spark")} 运行巡检</button></div>
      <p class="form-message" id="task-state" role="status"></p></form></section>
      <section class="panel"><div class="panel-head"><div><h2>任务记录</h2><p>最近创建的任务排在前面。</p></div></div>
      <div id="task-list">${taskRows(tasks, "tasks")}</div></section></div>
      ${task ? `<section class="panel progress" id="task-progress" aria-live="polite">${taskProgress(task)}</section>` : ""}
    </div>`;
}

export const taskList = (tasks: Task[]) => taskRows(tasks, "tasks");

export function reportList(tasks: Task[]) {
  return `${heading("巡检报告", "查看巡检生成的报告和依据。", button("#tasks", "发起巡检", "plus", "primary"))}
    <section class="panel flow"><div class="panel-head"><h2>报告记录</h2></div>
      ${taskRows(tasks.filter(task => task.status === "succeeded"), "reports")}</section>`;
}

const driverNames = {
  orders: "订单量下降",
  average_order_value: "客单价下降",
  both: "订单量与客单价均下降",
  insufficient_orders: "零订单，无法拆分贡献",
};
const itemDriverNames = {
  count: "订单项数下降",
  average: "每订单项销售额下降",
  both: "订单项数与每订单项销售额均下降",
  insufficient_count: "零订单项，无法拆分贡献",
};

function contribution(value: number | null) {
  if (value === null) return "无法拆分贡献";
  const sign = value < 0 ? "−" : value > 0 ? "+" : "";
  return `销售额贡献 ${sign}${money(Math.abs(value))}`;
}

function average(value: number | null) {
  return value === null ? "—" : money(value);
}

function evidenceFor(finding: Finding) {
  const items = finding.order_item_diagnosis;
  if (items) {
    return {
      title: itemDriverNames[items.driver],
      factors: [
        ["订单项数", `${number.format(items.baseline_count)} → ${number.format(items.count)} 项`,
          items.count_effect_cents],
        ["每订单项销售额", `${average(items.baseline_average_cents)} → ${average(items.average_cents)}`,
          items.average_effect_cents],
      ] as const,
    };
  }
  const orders = finding.diagnosis;
  if (!orders) return null;
  return {
    title: driverNames[orders.driver],
    factors: [
      ["订单量", `${number.format(orders.baseline_orders)} → ${number.format(orders.orders)} 笔`,
        orders.order_count_effect_cents],
      ["客单价", `${average(orders.baseline_average_order_cents)} → ${average(orders.average_order_cents)}`,
        orders.average_order_value_effect_cents],
    ] as const,
  };
}

function reportDiagnoses(findings: Finding[]) {
  const diagnosed = findings.flatMap(finding => {
    const evidence = evidenceFor(finding);
    return evidence ? [{ finding, evidence }] : [];
  });
  if (!diagnosed.length) return "";
  return `<section class="panel diagnosis-panel" aria-labelledby="diagnosis-title">
    <div class="panel-head"><div><h2 id="diagnosis-title">销售额下降诊断</h2>
    <p>正贡献表示抵消了部分下降。</p></div></div>
    ${diagnosed.map(({ finding: { date, baseline_date }, evidence }, index) =>
      `<details class="diagnosis" ${index === 0 ? "open" : ""}>
        <summary><span>${escape(date)} <small>对比 ${escape(baseline_date)}</small></span>
          <strong>${evidence.title}</strong></summary>
        <dl class="diagnosis-evidence">
          ${evidence.factors.map(([label, change, effect]) =>
            `<div><dt>${label}</dt><dd>${change}<small>${contribution(effect)}</small></dd></div>`).join("")}
        </dl>
      </details>`).join("")}
  </section>`;
}

export function reportDetails(report: Report, taskId: string) {
  return `<a class="backlink text-link" href="#reports">← 返回报告列表</a>
    ${heading("Amazon US · 经营巡检报告", `${escape(report.dataset.name)} · ${datasetSource(report.dataset)} · ${range(report.dataset)}`,
      button(api.reportDownload(taskId), "下载 Markdown", "download", "primary"))}
    ${metricCards(report.metrics, report.dataset)}
    <section class="panel"><div class="panel-head"><div><h2>待复查日期</h2>
      <p>销售额比前一连续自然日下降至少 20%，且基准日销售额大于零。</p></div>
      <span class="badge">${report.findings.length} 条发现</span></div>
      ${report.findings.length ? `<div class="table-wrap"><table><thead><tr><th>日期</th><th>销售额</th>
      <th>基准日期</th><th>基准销售额</th><th>变化</th></tr></thead><tbody>
      ${report.findings.map(finding => `<tr><td>${escape(finding.date)}</td><td>${money(finding.revenue_cents)}</td>
      <td>${escape(finding.baseline_date)}</td><td>${money(finding.baseline_cents)}</td>
      <td><span class="badge failed">−${((1 - finding.revenue_cents / finding.baseline_cents) * 100).toFixed(1)}%</span></td></tr>`).join("")}</tbody></table></div>`
      : '<div class="empty">该区间内未发现符合条件的日期。</div>'}
    </section>
    ${reportDiagnoses(report.findings)}`;
}
