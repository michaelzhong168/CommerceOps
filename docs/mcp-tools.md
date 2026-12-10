# CommerceOps 本地只读 MCP

一个 MCP 进程由宿主通过标准输入输出启动。配置必须指定一个工作区数据库文件和一个数据集 ID。MCP 以只读模式打开已有 SQLite 工作区。桌面应用负责创建和升级工作区，两者可同时运行。

## 工具契约

| 工具 | 参数 | 结构化结果 |
| --- | --- | --- |
| `get_dataset_summary` | 无 | `dataset` 与 `metrics`，采用巡检 API 的口径和单位 |
| `get_daily_performance` | `date_from`、`date_to`，格式 YYYY-MM-DD，含首尾，最多 90 个自然日 | `dataset_id`、请求日期区间、`days`。缺失日期保持缺失，无匹配数据时返回空数组 |
| `get_latest_inspection_report` | `max_findings`，默认 20，范围 1 至 100 | `task_id`、`total_findings` 与 `report`，按任务完成时间选择报告。保留最近的异常日期并按日期升序返回。无已完成报告时，`task_id` 与 `report` 为空 |
| `find_knowledge` | `query`，1 至 160 字符，`limit` 默认 6，范围 1 至 20 | `dataset_id`、`query`、`mode` 与带资料文件名、片段原文和行号的 `hits` |

工具参数无工作区路径和数据集选择字段。指定数据集由宿主启动参数决定。同一工作区的其他数据集及报告无法枚举或读取。工具清单没有任务创建、写入、SQL、Shell、文件读取或网络请求能力。MCP 进程仅通过 stdio 接收请求。

## 配置本地 MCP 宿主

在桌面版打开工作台后，可从巡检 Markdown 的「数据集 ID」取得实际 ID。合成样例 ID 为 `sample`。以下例子读取合成样例。把路径中的用户名和应用位置改为本机实际值。

```json
{
  "mcpServers": {
    "commerceops": {
      "command": "/Applications/CommerceOps.app/Contents/Resources/runtime/bin/python3.13",
      "args": [
        "-I", "-B", "-m", "app.presentation.mcp_server",
        "--database", "/Users/YOUR_USER/Library/Application Support/CommerceOps/workspace.sqlite3",
        "--dataset-id", "sample"
      ]
    }
  }
}
```

从源码接入时，可在 `backend/` 下执行 `uv run --locked python -m app.presentation.mcp_server --database /absolute/path/workspace.sqlite3 --dataset-id sample`。开发用 Web 工作区默认位于项目的 `.commerceops/workspace.sqlite3`。

设置其他数据集 ID 会向该宿主开放对应经营数据与知识库检索结果。按数据使用范围选择可信宿主。字段口径与缺失值规则见 [巡检接口契约](inspection-contract.md)。检索范围见 [知识库契约](knowledge-retrieval.md)。工具传输与结构化结果采用 [官方 MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk)。
