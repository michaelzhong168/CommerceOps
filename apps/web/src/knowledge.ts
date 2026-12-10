import { api, type Dataset, type KnowledgeDocument, type KnowledgeHit } from "./api.js";
import { datasetSelect, escape, heading } from "./views.js";

function documentsList(documents: KnowledgeDocument[]) {
  if (!documents.length) return '<p class="empty">当前数据集还没有资料。</p>';
  return documents.map(document => `<div class="knowledge-file">
    <button type="button" class="text-link" data-source="${escape(document.id)}">${escape(document.name)}</button>
    <button type="button" class="text-link" data-delete="${escape(document.id)}"
      data-name="${escape(document.name)}">移除</button>
  </div>`).join("");
}

function hitsList(hits: KnowledgeHit[]) {
  return hits.map(hit => `<article class="knowledge-hit">
    <button type="button" class="text-link" data-source="${escape(hit.document_id)}"
      data-from="${hit.line_from}" data-to="${hit.line_to}">
      ${escape(hit.name)} <small>· 第 ${hit.line_from}–${hit.line_to} 行</small>
    </button>
    <blockquote>${escape(hit.text)}</blockquote>
  </article>`).join("");
}

export function knowledgeView(datasets: Dataset[], datasetId: string, documents: KnowledgeDocument[]) {
  return `${heading("知识库", "检索当前数据集的资料，并核对原文出处。", datasetSelect(datasets, datasetId))}
    <div class="panels knowledge" id="knowledge">
      <section class="panel">
        <div class="panel-head"><h2>检索资料</h2><small id="knowledge-index-state"></small></div>
        <form class="knowledge-search" id="knowledge-search">
          <label class="sr-only" for="knowledge-query">检索关键词</label>
          <input id="knowledge-query" name="q" type="search" maxlength="160"
            placeholder="输入关键词，如 退款、订单项数" required>
          <button type="submit" class="button primary">检索</button>
        </form>
        <p role="status" id="knowledge-search-state"></p>
        <div id="knowledge-hits"></div>
      </section>
      <section class="panel">
        <div class="panel-head"><div><h2>资料文件</h2><p>UTF-8 的 TXT 或 Markdown · 每份不超过 512 KiB</p></div></div>
        <form id="knowledge-upload">
          <label class="field">选择资料<input type="file" name="document" required
            accept=".txt,.md,.markdown,text/plain,text/markdown"></label>
          <div class="form-actions"><button type="submit" class="button primary">导入并索引</button></div>
        </form>
        <p role="status" id="knowledge-file-state"></p>
        <div id="knowledge-documents">${documentsList(documents)}</div>
      </section>
      <dialog id="knowledge-source" aria-labelledby="knowledge-source-title">
        <div class="panel-head">
          <h2 id="knowledge-source-title">原文</h2>
          <form method="dialog"><button type="submit" class="button">关闭</button></form>
        </div>
        <p id="knowledge-source-lines"></p>
        <pre id="knowledge-source-text"></pre>
      </dialog>
      <dialog id="knowledge-remove" aria-labelledby="knowledge-remove-title">
        <h2 id="knowledge-remove-title">移除资料</h2>
        <p id="knowledge-remove-name"></p>
        <form method="dialog" class="actions">
          <button type="submit" value="cancel" class="button" autofocus>取消</button>
          <button type="submit" value="remove" class="button primary">移除</button>
        </form>
      </dialog>
    </div>`;
}

function message(error: unknown) {
  return error instanceof Error ? error.message : "操作失败，请重试。";
}

export function bindKnowledge(container: HTMLElement, datasetId: string) {
  const root = container.querySelector<HTMLElement>("#knowledge")!;
  const searchStatus = root.querySelector<HTMLElement>("#knowledge-search-state")!;
  const indexStatus = root.querySelector<HTMLElement>("#knowledge-index-state")!;
  const fileStatus = root.querySelector<HTMLElement>("#knowledge-file-state")!;
  const hits = root.querySelector<HTMLElement>("#knowledge-hits")!;
  const documents = root.querySelector<HTMLElement>("#knowledge-documents")!;
  const source = root.querySelector<HTMLDialogElement>("#knowledge-source")!;
  const sourceTitle = root.querySelector<HTMLElement>("#knowledge-source-title")!;
  const sourceLines = root.querySelector<HTMLElement>("#knowledge-source-lines")!;
  const sourceText = root.querySelector<HTMLElement>("#knowledge-source-text")!;
  const remove = root.querySelector<HTMLDialogElement>("#knowledge-remove")!;
  const removeName = root.querySelector<HTMLElement>("#knowledge-remove-name")!;
  let selectedForRemoval = "";
  let sourceRevision = 0;
  let searchRevision = 0;
  let indexRevision = 0;
  let pendingRefresh: number | undefined;
  let lastQuery = "";

  async function search(query: string) {
    const revision = ++searchRevision;
    lastQuery = query;
    hits.replaceChildren();
    searchStatus.textContent = "正在检索…";
    try {
      const result = await api.searchKnowledge(datasetId, query);
      if (!root.isConnected || revision !== searchRevision) return;
      hits.innerHTML = hitsList(result.hits);
      searchStatus.textContent = result.hits.length
        ? `找到 ${result.hits.length} 个片段。${result.mode === "hybrid" ? " 已使用混合检索。" : ""}`
        : "没有匹配的资料。";
    } catch (error) {
      if (revision === searchRevision) searchStatus.textContent = message(error);
    }
  }

  async function refreshIndex() {
    if (!root.isConnected) return;
    const revision = ++indexRevision;
    window.clearTimeout(pendingRefresh);
    try {
      const state = await api.knowledgeIndex(datasetId);
      if (!root.isConnected || revision !== indexRevision) return;
      if (!state.model_available) {
        indexStatus.textContent = "关键词检索";
      } else if (state.indexed_chunks < state.total_chunks) {
        indexStatus.textContent = `语义索引 ${state.indexed_chunks}/${state.total_chunks}`;
        pendingRefresh = window.setTimeout(() => void refreshIndex(), 1000);
      } else {
        indexStatus.textContent = "混合检索可用";
      }
    } catch (error) {
      if (revision === indexRevision) indexStatus.textContent = message(error);
    }
  }

  async function reloadDocuments() {
    const updated = await api.knowledgeDocuments(datasetId);
    if (!root.isConnected) return;
    documents.innerHTML = documentsList(updated);
    void refreshIndex();
    if (lastQuery) await search(lastQuery);
  }

  async function showSource(documentId: string, from?: number, to?: number) {
    const revision = ++sourceRevision;
    sourceTitle.textContent = "正在读取原文…";
    sourceLines.textContent = "";
    sourceText.textContent = "";
    source.showModal();
    try {
      const result = await api.knowledgeSource(datasetId, documentId);
      if (!source.open || revision !== sourceRevision) return;
      sourceTitle.textContent = result.document.name;
      const lines = result.text.split("\n");
      if (from && to) {
        sourceLines.textContent = `第 ${from}–${to} 行`;
        sourceText.textContent = lines.slice(from - 1, to).join("\n");
      } else {
        sourceText.textContent = result.text;
      }
    } catch (error) {
      if (revision === sourceRevision) sourceTitle.textContent = message(error);
    }
  }

  root.addEventListener("submit", event => {
    const form = event.target;
    if (!(form instanceof HTMLFormElement)) return;
    if (form.id === "knowledge-search") {
      event.preventDefault();
      const query = String(new FormData(form).get("q") ?? "").trim();
      if (query) void search(query);
      else searchStatus.textContent = "请输入检索关键词。";
    }
    if (form.id === "knowledge-upload") {
      event.preventDefault();
      const file = new FormData(form).get("document");
      if (!(file instanceof File) || !file.name) return;
      const button = form.querySelector<HTMLButtonElement>("button")!;
      button.disabled = true;
      fileStatus.textContent = "正在导入并索引…";
      void api.importKnowledge(datasetId, file).then(async () => {
        form.reset();
        await reloadDocuments();
        fileStatus.textContent = "资料已导入。";
      }).catch(error => {
        fileStatus.textContent = message(error);
      }).finally(() => {
        button.disabled = false;
      });
    }
  });

  root.addEventListener("click", event => {
    if (!(event.target instanceof Element)) return;
    const data = event.target.closest<HTMLButtonElement>("button")?.dataset;
    if (data?.source) void showSource(data.source, Number(data.from), Number(data.to));
    if (data?.delete) {
      selectedForRemoval = data.delete;
      removeName.textContent = `移除「${data.name ?? ""}」及其检索索引？`;
      remove.returnValue = "";
      remove.showModal();
    }
  });

  remove.addEventListener("close", () => {
    const id = selectedForRemoval;
    selectedForRemoval = "";
    if (!id || remove.returnValue !== "remove") return;
    void api.deleteKnowledge(datasetId, id).then(async () => {
      await reloadDocuments();
      fileStatus.textContent = "资料已移除。";
    }).catch(error => {
      fileStatus.textContent = message(error);
    });
  });
  void refreshIndex();
}
