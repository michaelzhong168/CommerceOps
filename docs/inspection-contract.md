# 经营巡检接口与业务口径

## 输入和规则

CSV 使用 UTF-8，可带 BOM。表头为 `date,revenue,orders,refunds`，每个日期一行，日期用 YYYY-MM-DD。金额为非负美元，最多两位小数，订单数为非负整数。最多接受 2 MiB 或 3,660 行；任一行无效、重复日期或文件为空时，整批拒绝。

也接受美国站英文 Seller Central Business Reports → By Date → Sales and Traffic 或 Detail Page Sales and Traffic 的按日 CSV。识别 `Date`、`Ordered Product Sales`、`Total Order Items` 三列，允许更换列序和保留额外列。日期接受美国月/日/年或 ISO 格式。金额接受美元符号及美式千位分隔。每个日期仅一行，按 ASIN 或 SKU 汇总的文件应重新导出按日报表。两种格式走同一个导入接口。

Seller Central 的 `Ordered Product Sales` 是订购商品销售额，`Total Order Items` 是订单项数。报告按订单项数与每订单项销售额拆分贡献。Amazon 文件的订单总数、退款金额和退款金额率返回空值，即使文件有退款件数或件数退款率。全量列与 B2B 列分别统计，导入仅取全量列。[Amazon Business Reports 指标定义](https://sellercentral.amazon.com/help/hub/reference/external/202142060)

API 的数据集摘要新增 `format`，值为 `daily_summary` 或 `amazon_sales_traffic`。Amazon 每日明细和区间汇总的 `order_items` 为订单项数。其异常项的 `order_item_diagnosis` 提供数量和每项销售额的基准值、对照值及两项贡献。旧数据在首次启动时补齐格式，保留原数据集 ID 和报告记录。

金额计算使用整数分。退款金额率为总退款额 ÷ 总销售额，零销售额时显示空值。若某日销售额较上一连续自然日下降至少 20%，且基准日销售额为正，则记录待复查日期、基准日期和两日金额。缺失日期不插值。

## 销售额下降诊断

客单价等于当天销售额 ÷ 订单数。两天订单数均为正时，用两日平均客单价乘以订单数变化，计算订单量对销售额变化的贡献。客单价贡献等于两日平均订单数乘以客单价变化。计算使用未取整的客单价，仅在输出时取整到分，两项贡献相加等于两日销售额差额。正贡献表示抵消了部分下降。诊断标记取决于两个因子的下降方向，分别为 `orders`、`average_order_value` 或 `both`。

任一对照日为零订单时，仍返回两日订单量和可计算的单日客单价。收入贡献字段为空，标记为 `insufficient_orders`。诊断描述观测到的经营指标变化，流量、转化率或商品原因需要额外来源验证。

API v1 的发现项保留原有字段，新增 `diagnosis`，包含两日订单数、两日客单价（分）、两项销售额贡献（分）及 `driver`。旧报告从任务保存的原始数据集补充诊断，原始报告记录及异常日期继续保留。桌面、Web 与 Markdown 导出共用同一份诊断。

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
