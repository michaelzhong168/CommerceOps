import asyncio
import sqlite3
import sys
from pathlib import Path
from uuid import uuid4

import pytest
from mcp import Client, StdioServerParameters

from app.agent.runtime import LangGraphInspection
from app.application.inspection import InspectionService
from app.application.knowledge import import_knowledge
from app.infrastructure.csv_import import read_dataset
from app.infrastructure.knowledge_store import SQLiteKnowledgeStore
from app.infrastructure.sqlite_store import SQLiteInspectionStore

CSV = (
    b"date,revenue,orders,refunds\n"
    b"2026-12-04,1000,25,10\n2026-12-05,700,14,25\n"
    b"2026-12-06,420,12,5\n2026-12-08,400,10,5\n"
)


@pytest.fixture
def workspace(tmp_path: Path) -> tuple[Path, str, str, str, str]:
    database = tmp_path / "workspace with spaces.sqlite3"
    store = SQLiteInspectionStore(database)
    store.initialize()
    dataset = read_dataset("Selected dataset", CSV)
    other = read_dataset("Other dataset", CSV)
    store.save_dataset(dataset)
    store.save_dataset(other)
    knowledge = SQLiteKnowledgeStore(store)
    knowledge.initialize()
    import_knowledge(knowledge, dataset.id, "workflow.md", b"# Replenishment\nCheck lead times.")
    import_knowledge(knowledge, other.id, "private.txt", b"Replenishment PrivateMarker")
    service = InspectionService(store, LangGraphInspection())

    selected_tasks = [str(uuid4()), str(uuid4())]
    other_task = str(uuid4())
    for dataset_id, task_id in [
        (dataset.id, selected_tasks[0]),
        (dataset.id, selected_tasks[1]),
        (other.id, other_task),
    ]:
        store.create_task(dataset_id, task_id)
        assert service.run_next()
    store.create_task(dataset.id, str(uuid4()))  # A newer pending task has no report.
    return database, dataset.id, other.id, selected_tasks[1], other_task


def configured_client(database: Path, dataset_id: str, mode: str = "auto") -> Client:
    return Client(
        StdioServerParameters(
            command=sys.executable,
            args=[
                "-m",
                "app.presentation.mcp_server",
                "--database",
                str(database),
                "--dataset-id",
                dataset_id,
            ],
            cwd=Path(__file__).resolve().parents[1],
        ),
        mode=mode,
        read_timeout_seconds=10,
    )


@pytest.mark.parametrize("mode", ["auto", "legacy"])
def test_mcp_reports_are_scoped_and_read_only(workspace, mode):
    database, dataset_id, other_id, latest, other_task = workspace

    async def verify():
        async with configured_client(database, dataset_id, mode) as client:
            tools = (await client.list_tools()).tools
            assert {tool.name for tool in tools} == {
                "find_knowledge",
                "get_dataset_summary",
                "get_daily_performance",
                "get_latest_inspection_report",
            }
            assert all(
                tool.annotations
                and tool.annotations.read_only_hint
                and not tool.annotations.open_world_hint
                for tool in tools
            )
            for tool in tools:
                schema = tool.input_schema.get("properties", {})
                assert not {"database", "dataset_id", "task_id"}.intersection(schema)
                assert tool.output_schema

            totals = (await client.call_tool("get_dataset_summary")).structured_content
            assert totals["dataset"]["id"] == dataset_id
            assert totals["metrics"]["revenue_cents"] == 252_000
            override = await client.call_tool("get_dataset_summary", {"dataset_id": other_id})
            if not override.is_error:
                assert override.structured_content["dataset"]["id"] == dataset_id

            arguments = {"date_from": "2026-12-05", "date_to": "2026-12-08"}
            days = (await client.call_tool("get_daily_performance", arguments)).structured_content
            assert days["dataset_id"] == dataset_id
            assert [day["date"] for day in days["days"]] == [
                "2026-12-05",
                "2026-12-06",
                "2026-12-08",
            ]
            for invalid in (
                {"date_from": "2026-02-30", "date_to": "2026-03-01"},
                {"date_from": "2026-12-08", "date_to": "2026-12-05"},
                {"date_from": "2026-01-01", "date_to": "2026-12-31"},
            ):
                assert (await client.call_tool("get_daily_performance", invalid)).is_error

            result = await client.call_tool("get_latest_inspection_report", {"max_findings": 1})
            payload = result.structured_content
            assert payload["task_id"] == latest
            assert payload["report"]["dataset"]["id"] == dataset_id
            assert payload["total_findings"] == 2
            assert [item["date"] for item in payload["report"]["findings"]] == ["2026-12-06"]
            attempted_read = await client.call_tool(
                "get_latest_inspection_report", {"task_id": other_task}
            )
            if not attempted_read.is_error:
                assert attempted_read.structured_content["task_id"] == latest
            assert (
                await client.call_tool("get_latest_inspection_report", {"max_findings": 101})
            ).is_error
            assert (await client.call_tool("create_task", {"dataset_id": dataset_id})).is_error
            query = {"query": "Replenishment", "dataset_id": other_id}
            found = await client.call_tool("find_knowledge", query)
            assert [hit["name"] for hit in found.structured_content["hits"]] == ["workflow.md"]
            hidden = await client.call_tool("find_knowledge", {"query": "PrivateMarker"})
            assert hidden.structured_content["hits"] == []

    asyncio.run(verify())


def test_workspace_cannot_be_written_or_created_in_read_only_mode(tmp_path):
    database = tmp_path / "workspace.sqlite3"
    dataset = read_dataset("Selected dataset", CSV)
    reader = SQLiteInspectionStore(database, read_only=True)
    with pytest.raises(sqlite3.OperationalError):
        reader.get_dataset(dataset.id)
    assert not database.exists()
    writer = SQLiteInspectionStore(database)
    writer.initialize()
    writer.save_dataset(dataset)
    assert reader.get_dataset(dataset.id) == dataset
    with pytest.raises(sqlite3.OperationalError, match="readonly"):
        reader.create_task(dataset.id, str(uuid4()))

    async def verify_empty_report():
        async with configured_client(database, dataset.id) as client:
            result = await client.call_tool("get_latest_inspection_report")
            assert result.structured_content == {
                "task_id": None,
                "total_findings": 0,
                "report": None,
            }

    asyncio.run(verify_empty_report())
