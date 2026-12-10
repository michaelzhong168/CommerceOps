import logging
from collections.abc import Iterator
from typing import Protocol

from app.domain.inspection import Dataset, DatasetSummary, Report, Task, TaskStatus

LOG = logging.getLogger(__name__)


class ResourceMissing(LookupError):
    pass


class Conflict(ValueError):
    pass


class InspectionStore(Protocol):
    def save_dataset(self, dataset: Dataset) -> None: ...
    def list_datasets(self) -> list[DatasetSummary]: ...
    def get_dataset(self, dataset_id: str) -> Dataset: ...
    def create_task(self, dataset_id: str, request_id: str) -> Task: ...
    def list_tasks(self, status: TaskStatus | None) -> list[Task]: ...
    def get_task(self, task_id: str) -> Task: ...
    def claim_task(self) -> Task | None: ...
    def record_step(self, task_id: str, completed_steps: int) -> None: ...
    def finish(self, task_id: str, report: Report) -> None: ...
    def fail(self, task_id: str, error: str) -> None: ...
    def get_report(self, task_id: str) -> Report: ...


class InspectionRuntime(Protocol):
    def run(self, dataset: Dataset) -> Iterator[int | Report]: ...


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
