"""Serve the selected CommerceOps dataset to a local MCP host over stdio."""

import argparse
import re
import sqlite3
from dataclasses import dataclass, replace
from datetime import date
from pathlib import Path
from typing import Annotated

from mcp.server import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

from app.application.inspection import ResourceMissing, read_report
from app.application.knowledge import search_knowledge
from app.domain.inspection import DailyPerformance, DatasetSummary, Metrics, Report, describe, total
from app.domain.knowledge import (
    MAX_QUERY_CHARS,
    MAX_SEARCH_HITS,
    InvalidKnowledge,
    KnowledgeResults,
)
from app.infrastructure.knowledge_store import SQLiteKnowledgeStore
from app.infrastructure.semantic_embedding import local_encoder
from app.infrastructure.sqlite_store import SQLiteInspectionStore

READ_ONLY = ToolAnnotations(
    read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)
DateInput = Annotated[str, Field(pattern=r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")]
FindingLimit = Annotated[int, Field(strict=True, ge=1, le=100)]
KnowledgeQuery = Annotated[str, Field(min_length=1, max_length=MAX_QUERY_CHARS)]
KnowledgeLimit = Annotated[int, Field(strict=True, ge=1, le=MAX_SEARCH_HITS)]


@dataclass(frozen=True)
class DatasetMetrics:
    dataset: DatasetSummary
    metrics: Metrics


@dataclass(frozen=True)
class DailyPerformanceWindow:
    dataset_id: str
    date_from: str
    date_to: str
    days: tuple[DailyPerformance, ...]


@dataclass(frozen=True)
class LatestInspectionReport:
    task_id: str | None
    total_findings: int
    report: Report | None


def create_server(database: Path, dataset_id: str) -> MCPServer[None]:
    store = SQLiteInspectionStore(database, read_only=True)
    dataset = store.get_dataset(dataset_id)
    knowledge = SQLiteKnowledgeStore(store, local_encoder())
    server: MCPServer[None] = MCPServer(
        "CommerceOps",
        instructions=(
            "A read-only view of one local CommerceOps dataset. Dates are business dates, "
            "money is in integer US cents, and null indicates unavailable data."
        ),
        log_level="WARNING",
    )

    @server.tool(annotations=READ_ONLY, structured_output=True)
    def get_dataset_summary() -> DatasetMetrics:
        """Return the selected dataset's source, coverage, and cumulative metrics."""
        return DatasetMetrics(describe(dataset), total(dataset.days))

    @server.tool(annotations=READ_ONLY, structured_output=True)
    def get_daily_performance(date_from: DateInput, date_to: DateInput) -> DailyPerformanceWindow:
        """Read daily data in an inclusive YYYY-MM-DD window of up to 90 days."""
        try:
            start, end = date.fromisoformat(date_from), date.fromisoformat(date_to)
        except ValueError as error:
            raise ToolError("Provide valid YYYY-MM-DD business dates.") from error
        if not 0 <= (end - start).days < 90:
            raise ToolError("Provide an ascending date range of no more than 90 calendar days.")
        days = tuple(day for day in dataset.days if date_from <= day.date <= date_to)
        return DailyPerformanceWindow(dataset.id, date_from, date_to, days)

    @server.tool(annotations=READ_ONLY, structured_output=True)
    def get_latest_inspection_report(max_findings: FindingLimit = 20) -> LatestInspectionReport:
        """Return the latest completed report and its most recent findings."""
        task_id = store.latest_report_task(dataset.id)
        if task_id is None:
            return LatestInspectionReport(None, 0, None)
        report = read_report(store, task_id, expected_dataset_id=dataset.id)
        latest_findings = report.findings[-max_findings:]
        return LatestInspectionReport(
            task_id, len(report.findings), replace(report, findings=latest_findings)
        )

    @server.tool(annotations=READ_ONLY, structured_output=True)
    def find_knowledge(query: KnowledgeQuery, limit: KnowledgeLimit = 6) -> KnowledgeResults:
        """Find exact excerpts and source line ranges in the selected dataset's knowledge base."""
        try:
            return search_knowledge(knowledge, dataset.id, query, limit)
        except InvalidKnowledge as error:
            raise ToolError(str(error)) from error
        except sqlite3.OperationalError as error:
            raise ToolError(
                "Cannot read the knowledge index. Open it in the current CommerceOps."
            ) from error

    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="CommerceOps read-only MCP server")
    parser.add_argument("--database", type=Path, required=True, help="Existing workspace SQLite")
    parser.add_argument("--dataset-id", required=True, help="ID of the only dataset accessible")
    args = parser.parse_args()
    if not re.fullmatch(r"sample|[a-f0-9]{64}", args.dataset_id):
        parser.error("Provide sample or a CommerceOps dataset ID.")
    if not args.database.is_file():
        parser.error("Workspace database not found. Open the workspace in CommerceOps first.")
    try:
        server = create_server(args.database, args.dataset_id)
    except ResourceMissing:
        parser.error("Dataset not found in this workspace.")
    except sqlite3.DatabaseError:
        parser.error("Cannot read the workspace. Open it with the current CommerceOps first.")
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
