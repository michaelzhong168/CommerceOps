"""Exercise the relocated app's bundled service without host Python dependencies."""

import asyncio
import http.cookiejar
import json
import os
import secrets
import selectors
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from contextlib import contextmanager, suppress
from pathlib import Path
from uuid import uuid4

TOKEN_HEADER = "X-CommerceOps-Session"


@contextmanager
def workspace(app: Path, database: Path):
    resources = app / "Contents" / "Resources"
    token = secrets.token_hex()
    command = [
        resources / "runtime" / "bin" / "python3.13",
        "-I",
        "-B",
        "-m",
        "app.desktop",
        resources / "web",
        database,
    ]
    with subprocess.Popen(
        command,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env={**os.environ, "PATH": "/usr/bin:/bin"},
    ) as server:
        assert server.stdin is not None and server.stdout is not None
        try:
            server.stdin.write((token + "\n").encode())
            server.stdin.flush()
            with selectors.DefaultSelector() as watcher:
                watcher.register(server.stdout, selectors.EVENT_READ)
                assert watcher.select(timeout=20), "Packaged workspace failed to start"
                port = int(server.stdout.readline())
            base = f"http://127.0.0.1:{port}"
            browser = urllib.request.build_opener(
                urllib.request.ProxyHandler({}),
                urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()),
            )
            try:
                browser.open(f"{base}/api/v1/tasks", timeout=5)
            except urllib.error.HTTPError as error:
                assert error.code == 403
            else:
                raise AssertionError("Desktop service exposed private tasks without a session")
            bootstrap = urllib.request.Request(f"{base}/", headers={TOKEN_HEADER: token})
            with browser.open(bootstrap, timeout=5) as page:
                assert b"CommerceOps" in page.read()
                assert "HttpOnly" in page.headers["Set-Cookie"]
            with browser.open(f"{base}/main.js", timeout=5) as script:
                assert b"navigate" in script.read()

            def request(path, *, data=None, headers=None):
                return browser.open(
                    urllib.request.Request(f"{base}/api/v1/{path}", data, headers or {}),
                    timeout=10,
                )

            yield request
        finally:
            with suppress(BrokenPipeError):
                server.stdin.close()
            try:
                assert server.wait(timeout=8) == 0, "Packaged workspace stopped unexpectedly"
            except subprocess.TimeoutExpired:
                server.kill()
                raise


def run_inspection(request, file_name: str, data: bytes) -> str:
    with request(
        f"datasets?name={file_name}", data=data, headers={"Content-Type": "text/csv"}
    ) as response:
        dataset_id = json.load(response)["id"]
    task_id = str(uuid4())
    task = json.dumps({"dataset_id": dataset_id, "request_id": task_id}).encode()
    with request("tasks", data=task, headers={"Content-Type": "application/json"}) as response:
        assert response.status == 202
    with request(f"tasks/{task_id}/events") as events:
        assert b'"succeeded"' in events.read()
    return task_id


async def verify_mcp_client(database: str, dataset_id: str, task_id: str) -> None:
    # This process runs with the relocated bundle's Python and installed dependencies.
    from mcp import Client, StdioServerParameters

    command = StdioServerParameters(
        command=sys.executable,
        args=[
            "-I",
            "-B",
            "-m",
            "app.presentation.mcp_server",
            "--database",
            database,
            "--dataset-id",
            dataset_id,
        ],
    )
    async with Client(command, read_timeout_seconds=10) as client:
        tools = (await client.list_tools()).tools
        assert len(tools) == 4
        totals = (await client.call_tool("get_dataset_summary")).structured_content
        assert totals["dataset"]["id"] == dataset_id
        assert totals["metrics"]["revenue_cents"] == 170_000
        result = (await client.call_tool("get_latest_inspection_report")).structured_content
        assert result["task_id"] == task_id
        knowledge = await client.call_tool("find_knowledge", {"query": "Replenishment"})
        assert knowledge.structured_content["hits"][0]["name"] == "release-notes.md"
        assert knowledge.structured_content["mode"] == "hybrid"


def verify(archive: Path) -> None:
    with tempfile.TemporaryDirectory(prefix="CommerceOps relocated ") as temp:
        directory = Path(temp)
        subprocess.run(["/usr/bin/ditto", "-x", "-k", archive, directory], check=True)
        app = directory / "CommerceOps.app"
        subprocess.run(["/usr/bin/codesign", "--verify", "--deep", "--strict", app], check=True)
        database = directory / "data" / "workspace.sqlite3"
        with workspace(app, database) as request:
            with request("sample.csv") as sample:
                assert "attachment" in sample.headers["Content-Disposition"]
            csv = (
                b"date,revenue,orders,refunds\n"
                b"2026-12-04,1000.00,25,10.00\n2026-12-05,700.00,14,25.00\n"
            )
            task_id = run_inspection(request, "release-check.csv", csv)
            with request(f"tasks/{task_id}/report") as report:
                payload = json.load(report)
                dataset_id = payload["dataset"]["id"]
                findings = payload["findings"]
                assert findings[0]["date"] == "2026-12-05"
                assert findings[0]["revenue_cents"] == 70_000
                diagnosis = findings[0]["diagnosis"]
                assert diagnosis["order_count_effect_cents"] == -49_500
                assert diagnosis["average_order_value_effect_cents"] == 19_500
            with request(
                f"datasets/{dataset_id}/knowledge/documents?name=release-notes.md",
                data=b"# Replenishment\nCheck supplier lead times.",
                headers={"Content-Type": "text/plain"},
            ) as response:
                assert response.status == 201
            deadline = time.monotonic() + 20
            while True:
                with request(f"datasets/{dataset_id}/knowledge/index") as status:
                    indexed = json.load(status)
                assert indexed["model_available"]
                if indexed["indexed_chunks"] == indexed["total_chunks"] > 0:
                    break
                assert time.monotonic() < deadline, "Bundled indexing did not complete"
                time.sleep(0.25)

            amazon = (
                b"Date,Ordered Product Sales,Total Order Items,Units Refunded\n"
                b'12/4/2026,"$2,000.00","1,000",10\n12/5/2026,"$1,400.00",700,12\n'
            )
            amazon_task_id = run_inspection(request, "amazon-release-check.csv", amazon)

        with workspace(app, database) as request:
            with request(f"tasks/{task_id}/report.md") as download:
                assert task_id in download.headers["Content-Disposition"]
                document = download.read().decode()
                assert "$1,700.00" in document
                assert "订单量 −$495.00，客单价 +$195.00" in document
            with request(f"tasks/{amazon_task_id}/report.md") as download:
                document = download.read().decode()
                assert "订单项数 · 1,700 项" in document
                assert "退款额 · 未提供" in document
                assert "订单项数 −$600.00，每订单项销售额 $0.00" in document
            runtime = app / "Contents" / "Resources" / "runtime" / "bin" / "python3.13"
            subprocess.run(
                [
                    runtime,
                    "-I",
                    "-B",
                    Path(__file__).resolve(),
                    "--mcp-client",
                    database,
                    dataset_id,
                    task_id,
                ],
                check=True,
                timeout=30,
            )
        print(
            "Relocated app: signed, authenticated, imported both CSV formats, "
            "exported reports after restart, and served read-only MCP tools."
        )


if __name__ == "__main__":
    if sys.argv[1] == "--mcp-client":
        asyncio.run(verify_mcp_client(*sys.argv[2:]))
    else:
        verify(Path(sys.argv[1]).resolve())
