import { api, type Dataset, type Task } from "./api.js";
import { bindKnowledge, knowledgeView } from "./knowledge.js";
import {
  dashboard, dataImport, datasetSource, escape, navigation, pages, reportDetails, reportList,
  taskList, taskProgress, tasksView, type Page,
} from "./views.js";

const content = document.querySelector<HTMLElement>("#content")!;
const nav = document.querySelector<HTMLElement>("#navigation")!;
const pageName = document.querySelector<HTMLElement>("#page-name")!;
const badge = document.querySelector<HTMLElement>("#source-badge")!;
const notice = document.querySelector<HTMLElement>("#notice")!;

let datasets: Dataset[] = [];
let tasks: Task[] = [];
let datasetId = "";
let routeRevision = 0;
let stream: EventSource | null = null;
let pendingRequest: { datasetId: string; id: string } | null = null;
let submittingTask = false;

function route(): { page: Page; id: string } {
  const [key, id = ""] = location.hash.slice(1).split("/");
  const page = key && Object.hasOwn(pages, key) ? key as Page : "home";
  return { page, id: /^[a-z0-9-]{1,64}$/i.test(id) ? id : "" };
}

function errorMessage(error: unknown): string {
  return error instanceof Error ? error.message : "操作未完成，请重试。";
}

function showNotice(text: string) {
  notice.textContent = text;
  notice.hidden = !text;
}

function feedback(id: string, text: string, error = false) {
  const region = document.getElementById(id);
  if (region) {
    region.textContent = text;
    region.classList.toggle("form-error", error);
  }
}

function updateTask(task: Task) {
  tasks = [task, ...tasks.filter(old => old.id !== task.id)]
    .sort((left, right) => right.created_at.localeCompare(left.created_at));
  const list = document.querySelector("#task-list");
  if (list) list.innerHTML = taskList(tasks);
  const progress = document.querySelector("#task-progress");
  if (progress) progress.innerHTML = taskProgress(task);
}

function monitor(task: Task) {
  if (task.status === "succeeded" || task.status === "failed") return;
  const subscription = api.events(task.id);
  stream = subscription;
  subscription.addEventListener("task", (event: MessageEvent<string>) => {
    if (stream !== subscription) return;
    const snapshot: Task = JSON.parse(event.data);
    showNotice("");
    updateTask(snapshot);
    if (snapshot.status === "succeeded" || snapshot.status === "failed") {
      subscription.close();
      stream = null;
    }
  });
  subscription.onerror = () => {
    if (stream === subscription) showNotice("任务事件连接中断，正在尝试重新连接。");
  };
}

async function navigate(focus = false) {
  const revision = ++routeRevision;
  stream?.close();
  stream = null;
  showNotice("");
  const { page, id } = route();
  nav.innerHTML = navigation(page);
  pageName.textContent = pages[page];
  document.title = `CommerceOps · ${pages[page]}`;
  content.innerHTML = '<p class="loading" role="status">正在加载工作区…</p>';
  if (focus) content.focus();

  try {
    const [loadedDatasets, loadedTasks] = await Promise.all([api.datasets(), api.tasks()]);
    if (revision !== routeRevision) return;
    datasets = loadedDatasets;
    tasks = loadedTasks;
    const requestedDataset = (page === "home" || page === "knowledge") && id ? id : datasetId;
    const matched = datasets.find(item => item.id === requestedDataset);
    if (page === "knowledge" && id && !matched) throw new Error("当前数据集不存在。");
    const selected = matched ?? datasets[0];
    if (!selected) throw new Error("工作区没有可用数据集。");
    datasetId = selected.id;
    badge.textContent = datasetSource(selected);

    let html: string;
    let activeTask: Task | null = null;
    switch (page) {
      case "home": {
        const details = await api.dataset(datasetId);
        html = dashboard(details, datasets, tasks);
        break;
      }
      case "data":
        html = dataImport(datasets);
        break;
      case "tasks":
        activeTask = id ? await api.task(id) : null;
        html = tasksView(datasets, datasetId, tasks, activeTask);
        break;
      case "reports":
        html = id ? reportDetails(await api.report(id), id) : reportList(tasks);
        break;
      case "knowledge":
        html = knowledgeView(datasets, datasetId, await api.knowledgeDocuments(datasetId));
        break;
    }
    if (revision !== routeRevision) return;
    content.innerHTML = html;
    if (page === "knowledge") bindKnowledge(content, selected.id);
    if (activeTask) monitor(activeTask);
  } catch (error) {
    if (revision !== routeRevision) return;
    content.innerHTML = `<section class="panel"><h1>${pages[page]}</h1><p class="form-error" role="alert">
      ${escape(errorMessage(error))}</p><button class="button" type="button" id="reload-view">重新加载</button>
      <a class="text-link" href="#${page === "home" ? "data" : page}">返回${page === "home" ? "数据导入" : pages[page]}</a></section>`;
  }
}

async function importFile(form: HTMLFormElement) {
  const file = new FormData(form).get("csv");
  if (!(file instanceof File) || !file.name) return;
  const button = form.querySelector<HTMLButtonElement>("button")!;
  button.disabled = true;
  feedback("import-state", "正在校验并导入…");
  try {
    const dataset = await api.importDataset(file);
    datasetId = dataset.id;
    if (form.isConnected) location.hash = `home/${dataset.id}`;
  } catch (error) {
    if (form.isConnected) feedback("import-state", errorMessage(error), true);
  } finally {
    button.disabled = false;
  }
}

async function runInspection(id: string, button: HTMLButtonElement) {
  if (!id || submittingTask) return;
  if (pendingRequest?.datasetId !== id) {
    pendingRequest = { datasetId: id, id: crypto.randomUUID() };
  }
  submittingTask = true;
  button.disabled = true;
  feedback("task-state", "正在提交巡检…");
  try {
    const task = await api.createTask(id, pendingRequest.id);
    pendingRequest = null;
    if (route().page === "tasks") location.hash = `tasks/${task.id}`;
  } catch (error) {
    if (button.isConnected) feedback("task-state", errorMessage(error), true);
  } finally {
    submittingTask = false;
    button.disabled = false;
  }
}

content.addEventListener("submit", event => {
  const form = event.target;
  if (!(form instanceof HTMLFormElement)) return;
  if (form.id === "import-form") {
    event.preventDefault();
    void importFile(form);
  }
  if (form.id === "task-form") {
    event.preventDefault();
    const id = String(new FormData(form).get("dataset") ?? "");
    void runInspection(id, form.querySelector<HTMLButtonElement>("button")!);
  }
});
content.addEventListener("change", event => {
  const target = event.target;
  if (target instanceof HTMLSelectElement && target.id === "dataset-select") {
    datasetId = target.value;
    const { page } = route();
    if (page === "home" || page === "knowledge") location.hash = `${page}/${datasetId}`;
  }
});
content.addEventListener("click", event => {
  const target = event.target;
  if (!(target instanceof Element)) return;
  const button = target.closest<HTMLButtonElement>("button");
  if (button?.id === "reload-view") void navigate(true);
  if (button?.dataset.retry) void runInspection(button.dataset.retry, button);
});
document.querySelector(".skip")?.addEventListener("click", event => {
  event.preventDefault();
  content.focus();
});
window.addEventListener("hashchange", () => void navigate(true));
void navigate();
