import logging
from collections.abc import Iterator
from dataclasses import replace
from typing import Protocol

from app.domain.inspection import (
    Dataset,
    DatasetSummary,
    Report,
    Task,
    TaskStatus,
    diagnose_revenue_drop,
)

LOG = logging.getLogger(__name__)


class ResourceMissing(LookupError):
    pass


class Conflict(ValueError):
    pass


class InspectionReadStore(Protocol):
    def get_dataset(self, dataset_id: str) -> Dataset: ...
    def get_report(self, task_id: str) -> Report: ...


class InspectionStore(InspectionReadStore, Protocol):
    def save_dataset(self, dataset: Dataset) -> None: ...
    def list_datasets(self) -> list[DatasetSummary]: ...
    def create_task(self, dataset_id: str, request_id: str) -> Task: ...
    def list_tasks(self, status: TaskStatus | None) -> list[Task]: ...
    def get_task(self, task_id: str) -> Task: ...
    def claim_task(self) -> Task | None: ...
    def record_step(self, task_id: str, completed_steps: int) -> None: ...
    def finish(self, task_id: str, report: Report) -> None: ...
    def fail(self, task_id: str, error: str) -> None: ...


class InspectionRuntime(Protocol):
    def run(self, dataset: Dataset) -> Iterator[int | Report]: ...


def read_report(
    store: InspectionReadStore, task_id: str, *, expected_dataset_id: str | None = None
) -> Report:
    report = store.get_report(task_id)
    if expected_dataset_id is not None and report.dataset.id != expected_dataset_id:
        raise ResourceMissing("报告不属于当前数据集。")
    if report.dataset.format == "amazon_sales_traffic" or all(
        finding.diagnosis is not None for finding in report.findings
    ):
        return report

    days = {day.date: day for day in store.get_dataset(report.dataset.id).days}
    return replace(
        report,
        findings=tuple(
            replace(
                finding,
                diagnosis=diagnose_revenue_drop(days[finding.baseline_date], days[finding.date]),
            )
            if finding.diagnosis is None
            else finding
            for finding in report.findings
        ),
    )


class InspectionService:
    def __init__(self, store: InspectionStore, runtime: InspectionRuntime) -> None:
        self.store = store
        self.runtime = runtime

    def run_next(self) -> bool:
        task = self.store.claim_task()
        if task is None:
            return False
        try:
            dataset = self.store.get_dataset(task.dataset_id)
            for result in self.runtime.run(dataset):
                if isinstance(result, Report):
                    self.store.finish(task.id, result)
                    return True
                self.store.record_step(task.id, result)
            raise RuntimeError("Inspection graph finished without a report")
        except Exception:
            LOG.exception("Inspection failed for task %s", task.id)
            self.store.fail(task.id, "巡检失败，请使用相同数据重新运行。")
        return True
