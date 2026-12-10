import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import asdict, dataclass
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from app.application.inspection import InspectionStore, read_report
from app.domain.inspection import (
    DailyPerformance,
    DatasetSummary,
    Finding,
    Metrics,
    Report,
    RevenueDriver,
    SalesDriver,
    Task,
    TaskStatus,
    describe,
    total,
)
from app.infrastructure.csv_import import MAX_BYTES, InvalidCSV, read_dataset


@dataclass(frozen=True)
class DatasetDetails:
    dataset: DatasetSummary
    days: tuple[DailyPerformance, ...]
    metrics: Metrics


class TaskRequest(BaseModel):
    dataset_id: str = Field(min_length=1, max_length=64)
    request_id: UUID


def dollars(value: int) -> str:
    return f"${value // 100:,}.{value % 100:02d}"


DRIVER_LABELS: dict[RevenueDriver, str] = {
    "orders": "订单量下降",
    "average_order_value": "客单价下降",
    "both": "订单量与客单价均下降",
    "insufficient_orders": "零订单，无法拆分贡献",
}
ITEM_DRIVER_LABELS: dict[SalesDriver, str] = {
    "count": "订单项数下降",
    "average": "每订单项销售额下降",
    "both": "订单项数与每订单项销售额均下降",
    "insufficient_count": "零订单项，无法拆分贡献",
}


def signed_dollars(value: int) -> str:
    sign = "−" if value < 0 else "+" if value > 0 else ""
    return sign + dollars(abs(value))


def average(value: int | None) -> str:
    return dollars(value) if value is not None else "—"


def diagnosis_lines(
    title: str,
    count: tuple[str, str, int, int, int | None],
    per_count: tuple[str, int | None, int | None, int | None],
) -> list[str]:
    count_label, unit, previous_count, current_count, count_effect = count
    average_label, previous_average, current_average, average_effect = per_count
    lines = [
        f"  - {title}",
        f"  - {count_label} · {previous_count:,} → {current_count:,} {unit}",
        f"  - {average_label} · {average(previous_average)} → {average(current_average)}",
    ]
    if count_effect is not None and average_effect is not None:
        lines.append(
            f"  - 销售额变化贡献 · {count_label} {signed_dollars(count_effect)}，"
            f"{average_label} {signed_dollars(average_effect)}"
        )
    return lines


def finding_markdown(finding: Finding) -> str:
    lines = [
        f"- {finding.date} 的销售额为 {dollars(finding.revenue_cents)}，"
        f"{finding.baseline_date} 为 {dollars(finding.baseline_cents)}。"
    ]
    diagnosis = finding.diagnosis
    if diagnosis is not None:
        lines.extend(
            diagnosis_lines(
                DRIVER_LABELS[diagnosis.driver],
                (
                    "订单量",
                    "笔",
                    diagnosis.baseline_orders,
                    diagnosis.orders,
                    diagnosis.order_count_effect_cents,
                ),
                (
                    "客单价",
                    diagnosis.baseline_average_order_cents,
                    diagnosis.average_order_cents,
                    diagnosis.average_order_value_effect_cents,
                ),
            )
        )
    item_diagnosis = finding.order_item_diagnosis
    if item_diagnosis is not None:
        lines.extend(
            diagnosis_lines(
                ITEM_DRIVER_LABELS[item_diagnosis.driver],
                (
                    "订单项数",
                    "项",
                    item_diagnosis.baseline_count,
                    item_diagnosis.count,
                    item_diagnosis.count_effect_cents,
                ),
                (
                    "每订单项销售额",
                    item_diagnosis.baseline_average_cents,
                    item_diagnosis.average_cents,
                    item_diagnosis.average_effect_cents,
                ),
            )
        )
    return "\n".join(lines)


def markdown(report: Report) -> str:
    dataset = report.dataset
    metrics = report.metrics
    rate = metrics.refund_rate_bps
    rate_text = "—" if rate is None else f"{rate // 100}.{rate % 100:02d}%"
    source = "合成样例" if dataset.source == "sample" else "本地 CSV"
    if dataset.format == "amazon_sales_traffic":
        source = "Amazon Seller Central · 按日销售与流量"
    sales_label = "订购商品销售额" if dataset.format == "amazon_sales_traffic" else "销售额"
    count = (
        f"订单项数 · {metrics.order_items:,} 项"
        if metrics.order_items is not None
        else f"订单 · {metrics.orders:,} 笔"
        if metrics.orders is not None
        else "订单 · 未提供"
    )
    refunds = (
        f"{dollars(metrics.refund_cents)} USD" if metrics.refund_cents is not None else "未提供"
    )
    if metrics.refund_cents is None:
        rate_text = "未提供"
    findings = [finding_markdown(finding) for finding in report.findings]
    return "\n".join(
        [
            "# Amazon US · 经营巡检报告",
            "",
            f"- 数据来源 · {source}",
            f"- 数据集 ID · `{dataset.id}`",
            f"- 日期区间 · {dataset.date_from} 至 {dataset.date_to}",
            f"- 记录天数 · {dataset.day_count}",
            "",
            "## 汇总指标",
            f"- {sales_label} · {dollars(metrics.revenue_cents)} USD",
            f"- {count}",
            f"- 退款额 · {refunds}",
            f"- 退款金额率 · {rate_text}",
            "",
            "## 待复查日期",
            "标记较前一连续自然日下降至少 20% 的销售额。基准日销售额须大于零。",
            "",
            *(findings or ["该区间内未发现符合条件的日期。"]),
            *(["", "正贡献表示抵消了部分下降。"] if findings else []),
            "",
        ]
    )


def api_router(store: InspectionStore, sample_csv: bytes) -> APIRouter:
    router = APIRouter(prefix="/api/v1")

    @router.get("/sample.csv", response_class=Response)
    def sample_download() -> Response:
        return Response(
            sample_csv,
            media_type="text/csv",
            headers={"Content-Disposition": 'attachment; filename="commerceops-sample.csv"'},
        )

    @router.get("/datasets")
    def datasets() -> list[DatasetSummary]:
        return store.list_datasets()

    @router.post(
        "/datasets",
        status_code=201,
        openapi_extra={
            "requestBody": {
                "required": True,
                "content": {"text/csv": {"schema": {"type": "string"}}},
            }
        },
    )
    async def import_dataset(
        request: Request,
        name: Annotated[str, Query(min_length=1, max_length=180, pattern=r"^[^\x00-\x1f\x7f]+$")],
    ) -> DatasetSummary:
        media_type = request.headers.get("content-type", "").partition(";")[0].strip()
        if media_type.lower() != "text/csv":
            raise HTTPException(415, "请求体必须是 text/csv。")
        if not name.strip():
            raise HTTPException(422, "请提供数据集名称。")
        content = bytearray()
        async for chunk in request.stream():
            if len(content) + len(chunk) > MAX_BYTES:
                raise HTTPException(413, "CSV 文件不能超过 2 MiB。")
            content.extend(chunk)
        try:
            dataset = await run_in_threadpool(read_dataset, name.strip(), bytes(content))
        except InvalidCSV as error:
            raise HTTPException(422, str(error)) from error
        await run_in_threadpool(store.save_dataset, dataset)
        return describe(dataset)

    @router.get("/datasets/{dataset_id}")
    def dataset_details(dataset_id: str) -> DatasetDetails:
        dataset = store.get_dataset(dataset_id)
        return DatasetDetails(describe(dataset), dataset.days, total(dataset.days))

    @router.get("/tasks")
    def tasks(status: TaskStatus | None = None) -> list[Task]:
        return store.list_tasks(status)

    @router.post("/tasks", status_code=202)
    def create_task(data: TaskRequest) -> Task:
        return store.create_task(data.dataset_id, str(data.request_id))

    @router.get("/tasks/{task_id}")
    def task(task_id: UUID) -> Task:
        return store.get_task(str(task_id))

    @router.get("/tasks/{task_id}/events", response_class=StreamingResponse)
    async def task_events(task_id: UUID) -> StreamingResponse:
        initial = await run_in_threadpool(store.get_task, str(task_id))

        async def events() -> AsyncIterator[str]:
            previous: Task | None = None
            snapshot = initial
            while True:
                if snapshot != previous:
                    payload = json.dumps(asdict(snapshot), ensure_ascii=False)
                    yield f"event: task\ndata: {payload}\n\n"
                    previous = snapshot
                if snapshot.status in ("succeeded", "failed"):
                    return
                await asyncio.sleep(0.25)
                snapshot = await run_in_threadpool(store.get_task, str(task_id))

        return StreamingResponse(
            events(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"}
        )

    @router.get("/tasks/{task_id}/report")
    def report(task_id: UUID) -> Report:
        return read_report(store, str(task_id))

    @router.get("/tasks/{task_id}/report.md", response_class=Response)
    def report_download(task_id: UUID) -> Response:
        content = markdown(read_report(store, str(task_id)))
        return Response(
            content,
            media_type="text/markdown",
            headers={"Content-Disposition": f'attachment; filename="inspection-{task_id}.md"'},
        )

    return router
