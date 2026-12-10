# 本地知识库与混合检索

知识库以经营数据集为范围，适合保存运营 SOP、字段说明和复盘资料。支持 UTF-8 编码的 TXT 与 Markdown，每份文件上限 512 KiB。导入后内容和索引在同一事务提交。重复导入同名同内容会复用已有文档。移除资料会同时移除对应检索索引。

## 检索和出处

应用对中英文关键词建立本地 FTS5 索引。中文支持单字和相邻字对。关键词侧优先完整词组，并按 BM25 排序。语义侧使用多语言 E5 小模型，在本机计算问题与资料片段的相似度。两侧按倒数排名融合，匹配两侧的片段获得更高排名。[SQLite FTS5 排序文档](https://sqlite.org/fts5.html#the_bm25_function) · [多语言 E5 模型卡](https://huggingface.co/intfloat/multilingual-e5-small)

每个结果包含文件名、原文和从 1 开始的行号。长行可能拆成若干片段，点击出处可查看对应原始整行。工作区在后台补齐已有资料的向量，新资料可先用关键词检索。界面显示向量索引进度，搜索结果标明使用的检索方式。

macOS 安装包随附经 SHA-256 校验的模型与分词器。资料和问题在本机处理。开发用 Web 可用 `python3 scripts/prepare_embedding_model.py dist/models/multilingual-e5-small` 准备模型，再将 `COMMERCEOPS_EMBEDDING_DIR` 指向该目录的绝对路径。无模型的源码工作区提供关键词检索。

桌面和 Web 可导入、检索、查看原文及移除资料。MCP 仅提供 `find_knowledge`，使用进程启动时绑定的数据集，返回最多 20 条带出处的结果。

## HTTP 契约

路径前缀为 `/api/v1/datasets/{dataset_id}/knowledge`。

| 方法与路径 | 行为 |
| --- | --- |
| `GET /documents` | 当前数据集的资料清单 |
| `GET /index` | 当前数据集的向量索引进度及模型可用状态 |
| `POST /documents?name=...` | 导入原始 UTF-8 文本，接受 `text/plain` 或 `text/markdown` |
| `GET /documents/{id}` | 读取资料元数据和原文 |
| `DELETE /documents/{id}` | 移除资料及其索引 |
| `GET /search?q=...&limit=6` | 检索当前数据集，`limit` 支持 1 至 20，`mode` 为 `keyword` 或 `hybrid` |

## 验收基线

使用四份合成运营资料和十个中文、英文关键词。验收检查首条命中文件及引用原文，并另行验证数据集隔离、重复导入、无效输入、移除索引和重启。

完整 Phase 06 的公开语料评测使用固定版本的五份 Amazon 官方 API 定义，覆盖销售、流量、FBA 库存、入库、财务和订单。22 个中英文业务问题的预期来源逐条标注在评测脚本。上线门槛为混合检索的前三命中至少 20 个，且高于同一语料的关键词基线。评测还逐条核对命中片段与原文行号。[Amazon 官方评测语料版本](https://github.com/amzn/selling-partner-api-models/tree/d2f82d9afd02b18f3ba8ac9c4773b06a3475eb01)

| 检索方式 | 首条命中 | 前三命中 | MRR@5 |
| --- | ---: | ---: | ---: |
| 关键词 | 5 / 22 | 8 / 22 | 0.292 |
| 混合 | 19 / 22 | 20 / 22 | 0.886 |

在 `backend/` 下复现评测。参数指向已准备的模型，首次运行会从固定的官方版本读取公开语料。

```sh
uv run --locked python -m evaluations.knowledge_retrieval \
  --model-dir ../dist/models/multilingual-e5-small \
  --source-dir ../dist/eval/amazon
```
