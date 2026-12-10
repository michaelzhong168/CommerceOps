# 经营巡检接口与业务口径

## 输入和规则

CSV 使用 UTF-8，可带 BOM。表头为 `date,revenue,orders,refunds`，每个日期一行，日期用 YYYY-MM-DD。金额为非负美元，最多两位小数，订单数为非负整数。最多接受 2 MiB 或 3,660 行；任一行无效、重复日期或文件为空时，整批拒绝。

金额计算使用整数分。退款金额率为总退款额 ÷ 总销售额，零销售额时显示空值。若某日销售额较上一连续自然日下降至少 20%，且基准日销售额为正，则记录待复查日期、基准日期和两日金额。缺失日期不插值。

## API v1

| 方法与路径 | 结果 |
| --- | --- |
| GET /api/v1/sample.csv | 下载可用于导入的合成样例 |
| GET /api/v1/datasets | 本地数据集和样例数据摘要 |
| POST /api/v1/datasets | 请求体为原始 `text/csv`，返回建好的数据集。可使用 `name` 查询参数 |
| GET /api/v1/datasets/{id} | 原始日汇总、区间、指标与来源 |
| GET /api/v1/tasks | 巡检任务列表，可按 `status` 筛选 |
| POST /api/v1/tasks | 提交 `dataset_id` 和客户端 UUID `request_id`，返回任务。同一请求 ID 可用于安全重试 |
| GET /api/v1/tasks/{id} | 当前状态及已完成步骤 |
| GET /api/v1/tasks/{id}/events | SSE `task` 事件，内容为完整任务快照，终止态后关闭 |
| GET /api/v1/tasks/{id}/report | 成功任务的结构化巡检报告 |
| GET /api/v1/tasks/{id}/report.md | 下载同一报告的 Markdown 文件 |

未知资源返回 404。任务尚未生成报告或请求 UUID 冲突返回 409。格式错误及业务校验返回 422。超限返回 413。运行时的实际 JSON Schema 由本地 /docs 提供。
