export interface Dataset {
  id: string;
  name: string;
  source: "sample" | "csv";
  format: "daily_summary" | "amazon_sales_traffic";
  date_from: string;
  date_to: string;
  day_count: number;
}

export interface Day {
  date: string;
  revenue_cents: number;
  orders: number | null;
  refund_cents: number | null;
  order_items: number | null;
}

export interface Metrics {
  revenue_cents: number;
  orders: number | null;
  refund_cents: number | null;
  order_items: number | null;
  refund_rate_bps: number | null;
}

export interface DatasetDetails {
  dataset: Dataset;
  days: Day[];
  metrics: Metrics;
}

export type TaskStatus = "queued" | "running" | "succeeded" | "failed";

export interface Task {
  id: string;
  dataset_id: string;
  dataset_name: string;
  status: TaskStatus;
  completed_steps: number;
  created_at: string;
  updated_at: string;
  error: string | null;
}

interface RevenueDiagnosis {
  baseline_orders: number;
  orders: number;
  baseline_average_order_cents: number | null;
  average_order_cents: number | null;
  order_count_effect_cents: number | null;
  average_order_value_effect_cents: number | null;
  driver: "orders" | "average_order_value" | "both" | "insufficient_orders";
}

interface OrderItemDiagnosis {
  baseline_count: number;
  count: number;
  baseline_average_cents: number | null;
  average_cents: number | null;
  count_effect_cents: number | null;
  average_effect_cents: number | null;
  driver: "count" | "average" | "both" | "insufficient_count";
}

export interface Finding {
  date: string;
  baseline_date: string;
  revenue_cents: number;
  baseline_cents: number;
  diagnosis?: RevenueDiagnosis | null;
  order_item_diagnosis?: OrderItemDiagnosis | null;
}

export interface Report {
  dataset: Dataset;
  metrics: Metrics;
  findings: Finding[];
}

export interface KnowledgeDocument {
  id: string;
  name: string;
  created_at: string;
}

interface KnowledgeSource {
  document: KnowledgeDocument;
  text: string;
}

export interface KnowledgeHit {
  document_id: string;
  name: string;
  line_from: number;
  line_to: number;
  text: string;
}

interface KnowledgeResults {
  dataset_id: string;
  query: string;
  hits: KnowledgeHit[];
  mode: "keyword" | "hybrid";
}

interface KnowledgeIndex {
  model_available: boolean;
  indexed_chunks: number;
  total_chunks: number;
}

const base = "/api/v1";
const taskPath = (id: string) => `/tasks/${encodeURIComponent(id)}`;
const knowledgePath = (id: string) => `/datasets/${encodeURIComponent(id)}/knowledge`;
const documentPath = (id: string, document: string) =>
  `${knowledgePath(id)}/documents/${encodeURIComponent(document)}`;

async function send(path: string, options?: RequestInit): Promise<Response> {
  const response = await fetch(base + path, { cache: "no-store", ...options });
  if (!response.ok) {
    const body: { detail?: unknown } = await response.json().catch(() => ({}));
    const validation = Array.isArray(body.detail) ? body.detail[0]?.msg : null;
    throw new Error(
      typeof body.detail === "string" ? body.detail :
        typeof validation === "string" ? validation : `请求失败（${response.status}）`
    );
  }
  return response;
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  return (await send(path, options)).json() as Promise<T>;
}

export const api = {
  datasets: () => request<Dataset[]>("/datasets"),
  dataset: (id: string) => request<DatasetDetails>(`/datasets/${encodeURIComponent(id)}`),
  importDataset: (file: File) => request<Dataset>(`/datasets?name=${encodeURIComponent(file.name)}`, {
    method: "POST",
    headers: { "Content-Type": "text/csv" },
    body: file,
  }),
  tasks: () => request<Task[]>("/tasks"),
  task: (id: string) => request<Task>(taskPath(id)),
  createTask: (datasetId: string, requestId: string) => request<Task>("/tasks", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ dataset_id: datasetId, request_id: requestId }),
  }),
  events: (id: string) => new EventSource(`${base}${taskPath(id)}/events`),
  report: (id: string) => request<Report>(`${taskPath(id)}/report`),
  reportDownload: (id: string) => `${base}${taskPath(id)}/report.md`,
  knowledgeDocuments: (id: string) =>
    request<KnowledgeDocument[]>(`${knowledgePath(id)}/documents`),
  knowledgeIndex: (id: string) => request<KnowledgeIndex>(`${knowledgePath(id)}/index`),
  importKnowledge: (id: string, file: File) => request<KnowledgeDocument>(
    `${knowledgePath(id)}/documents?name=${encodeURIComponent(file.name)}`,
    { method: "POST", headers: { "Content-Type": "text/plain" }, body: file },
  ),
  knowledgeSource: (id: string, document: string) =>
    request<KnowledgeSource>(documentPath(id, document)),
  deleteKnowledge: async (id: string, document: string) => {
    await send(documentPath(id, document), { method: "DELETE" });
  },
  searchKnowledge: (id: string, query: string) =>
    request<KnowledgeResults>(`${knowledgePath(id)}/search?q=${encodeURIComponent(query)}`),
};
