import json
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from dataclasses import asdict
from datetime import UTC, datetime
from pathlib import Path

from pydantic import TypeAdapter

from app.application.inspection import Conflict, ResourceMissing
from app.domain.inspection import (
    DailyPerformance,
    Dataset,
    DatasetSummary,
    Report,
    Task,
    TaskStatus,
    describe,
)

SCHEMA = """
CREATE TABLE IF NOT EXISTS datasets (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    source TEXT NOT NULL CHECK (source IN ('sample', 'csv')),
    format TEXT NOT NULL DEFAULT 'daily_summary'
        CHECK (format IN ('daily_summary', 'amazon_sales_traffic')),
    date_from TEXT NOT NULL,
    date_to TEXT NOT NULL,
    day_count INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    days TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tasks (
    id TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL REFERENCES datasets(id),
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'succeeded', 'failed')),
    completed_steps INTEGER NOT NULL CHECK (completed_steps BETWEEN 0 AND 3),
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    error TEXT,
    report TEXT,
    CHECK ((status = 'succeeded') = (report IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS tasks_status_created ON tasks(status, created_at);
CREATE INDEX IF NOT EXISTS tasks_latest_report ON tasks(dataset_id, updated_at DESC, id DESC)
    WHERE status = 'succeeded';
"""
TASK_FIELDS = """
SELECT tasks.id, dataset_id, datasets.name AS dataset_name,
       status, completed_steps, tasks.created_at, tasks.updated_at, error
FROM tasks JOIN datasets ON datasets.id = dataset_id
"""
REPORT = TypeAdapter(Report)


def now() -> str:
    return datetime.now(UTC).isoformat()


class SQLiteInspectionStore:
    def __init__(self, path: Path, *, read_only: bool = False) -> None:
        self.path = path
        self.read_only = read_only

    @contextmanager
    def connection(self) -> Iterator[sqlite3.Connection]:
        database = self.path.resolve().as_uri() + "?mode=ro" if self.read_only else self.path
        with closing(sqlite3.connect(database, uri=self.read_only)) as conn, conn:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA foreign_keys = ON")
            yield conn

    def initialize(self) -> None:
        with self.connection() as conn:
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA)
            conn.execute("BEGIN IMMEDIATE")
            if not any(
                column["name"] == "format" for column in conn.execute("PRAGMA table_info(datasets)")
            ):
                conn.execute(
                    "ALTER TABLE datasets ADD COLUMN format TEXT NOT NULL DEFAULT 'daily_summary' "
                    "CHECK (format IN ('daily_summary', 'amazon_sales_traffic'))"
                )
            conn.execute(
                """UPDATE tasks SET status = 'queued', completed_steps = 0, updated_at = ?
                   WHERE status = 'running'""",
                (now(),),
            )

    def save_dataset(self, dataset: Dataset) -> None:
        summary = describe(dataset)
        with self.connection() as conn:
            conn.execute(
                """INSERT INTO datasets
                   (id, name, source, format, date_from, date_to, day_count, created_at, days)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(id) DO NOTHING""",
                (
                    summary.id,
                    summary.name,
                    summary.source,
                    summary.format,
                    summary.date_from,
                    summary.date_to,
                    summary.day_count,
                    now(),
                    json.dumps([asdict(day) for day in dataset.days]),
                ),
            )

    def list_datasets(self) -> list[DatasetSummary]:
        with self.connection() as conn:
            rows = conn.execute(
                """SELECT id, name, source, format, date_from, date_to, day_count FROM datasets
                   ORDER BY created_at DESC, id DESC"""
            )
            return [DatasetSummary(**dict(row)) for row in rows]

    def get_dataset(self, dataset_id: str) -> Dataset:
        with self.connection() as conn:
            row = conn.execute(
                "SELECT id, name, source, format, days FROM datasets WHERE id = ?", (dataset_id,)
            ).fetchone()
        if row is None:
            raise ResourceMissing("数据集不存在。")
        days = tuple(DailyPerformance(**item) for item in json.loads(row["days"]))
        return Dataset(row["id"], row["name"], row["source"], days, row["format"])

    def create_task(self, dataset_id: str, request_id: str) -> Task:
        with self.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            existing = conn.execute(TASK_FIELDS + " WHERE tasks.id = ?", (request_id,)).fetchone()
            if existing:
                if existing["dataset_id"] != dataset_id:
                    raise Conflict("此请求编号已用于其他数据集。")
                return Task(**dict(existing))
            if not conn.execute("SELECT 1 FROM datasets WHERE id = ?", (dataset_id,)).fetchone():
                raise ResourceMissing("数据集不存在。")
            timestamp = now()
            conn.execute(
                """INSERT INTO tasks (id, dataset_id, status, completed_steps, created_at,
                   updated_at) VALUES (?, ?, 'queued', 0, ?, ?)""",
                (request_id, dataset_id, timestamp, timestamp),
            )
            return Task(
                **dict(conn.execute(TASK_FIELDS + " WHERE tasks.id = ?", (request_id,)).fetchone())
            )

    def list_tasks(self, status: TaskStatus | None) -> list[Task]:
        sql = TASK_FIELDS + " WHERE (? IS NULL OR status = ?) ORDER BY tasks.created_at DESC"
        with self.connection() as conn:
            return [Task(**dict(row)) for row in conn.execute(sql, (status, status))]

    def get_task(self, task_id: str) -> Task:
        with self.connection() as conn:
            row = conn.execute(TASK_FIELDS + " WHERE tasks.id = ?", (task_id,)).fetchone()
        if row is None:
            raise ResourceMissing("任务不存在。")
        return Task(**dict(row))

    def claim_task(self) -> Task | None:
        with self.connection() as conn:
            task = conn.execute(
                """UPDATE tasks SET status = 'running', updated_at = ?
                   WHERE id = (SELECT id FROM tasks WHERE status = 'queued'
                               ORDER BY created_at, id LIMIT 1)
                   RETURNING id""",
                (now(),),
            ).fetchone()
            if task is None:
                return None
            return Task(
                **dict(conn.execute(TASK_FIELDS + " WHERE tasks.id = ?", (task["id"],)).fetchone())
            )

    def record_step(self, task_id: str, completed_steps: int) -> None:
        with self.connection() as conn:
            updated = conn.execute(
                """UPDATE tasks SET completed_steps = ?, updated_at = ?
                   WHERE id = ? AND status = 'running' AND completed_steps = ?""",
                (completed_steps, now(), task_id, completed_steps - 1),
            )
            if updated.rowcount != 1:
                raise RuntimeError("Unexpected inspection step")

    def finish(self, task_id: str, report: Report) -> None:
        with self.connection() as conn:
            updated = conn.execute(
                """UPDATE tasks SET status = 'succeeded', completed_steps = 3,
                   report = ?, updated_at = ?
                   WHERE id = ? AND status = 'running' AND completed_steps = 2""",
                (REPORT.dump_json(report).decode(), now(), task_id),
            )
            if updated.rowcount != 1:
                raise RuntimeError("Task cannot be completed from its current state")

    def fail(self, task_id: str, error: str) -> None:
        with self.connection() as conn:
            conn.execute(
                """UPDATE tasks SET status = 'failed', error = ?, updated_at = ?
                   WHERE id = ? AND status = 'running'""",
                (error, now(), task_id),
            )

    def get_report(self, task_id: str) -> Report:
        with self.connection() as conn:
            row = conn.execute("SELECT report FROM tasks WHERE id = ?", (task_id,)).fetchone()
        if row is None:
            raise ResourceMissing("任务不存在。")
        if row["report"] is None:
            raise Conflict("此任务尚无报告。")
        return REPORT.validate_json(row["report"])

    def latest_report_task(self, dataset_id: str) -> str | None:
        with self.connection() as conn:
            row = conn.execute(
                """SELECT id FROM tasks WHERE dataset_id = ? AND status = 'succeeded'
                   ORDER BY updated_at DESC, id DESC LIMIT 1""",
                (dataset_id,),
            ).fetchone()
        return None if row is None else str(row["id"])
