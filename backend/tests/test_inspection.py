import json
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.application.inspection import InspectionService
from app.domain.inspection import DailyPerformance, Dataset, diagnose_revenue_drop
from app.infrastructure.csv_import import read_dataset
from app.infrastructure.sqlite_store import SQLiteInspectionStore
from app.main import create_app

CSV = (
    b"date,revenue,orders,refunds\r\n"
    b"2026-12-04,100.10,10,12.30\r\n"
    b"2026-12-05,80.08,5,0\r\n"
    b"2026-12-07,15.27,1,0.12\r\n"
)
HEADER = b"date,revenue,orders,refunds\n"
API = "/api/v1"
AMAZON_CSV = (
    b"Total Order Items,Date,Ordered Product Sales,Sessions,"
    b"Ordered Product Sales - B2B,Units Refunded\r\n"
    b'700,12/5/2026,"$1,400.00",302,$80.00,12\r\n'
    b'"1,000",12/4/2026,"$2,000.00",480,$220.00,10\r\n'
)


@pytest.fixture
def client(tmp_path: Path):
    app = create_app(tmp_path / "test.sqlite3", allowed_hosts=("testserver",), frontend=None)
    with TestClient(app) as test_client:
        yield test_client


def upload(client: TestClient, payload: bytes):
    return client.post(
        API + "/datasets",
        params={"name": "测试汇总.csv"},
        content=payload,
        headers={"Content-Type": "text/csv"},
    )


def test_csv_to_report(client: TestClient):
    sample = client.get(API + "/sample.csv")
    assert sample.status_code == 200
    assert sample.content.startswith(HEADER)
    imported = upload(client, b"\xef\xbb\xbf" + CSV)
    assert imported.status_code == 201, imported.text
    dataset_id = imported.json()["id"]
    assert upload(client, CSV).json()["id"] == dataset_id

    details = client.get(API + f"/datasets/{dataset_id}").json()
    assert details["metrics"] == {
        "revenue_cents": 19545,
        "orders": 16,
        "refund_cents": 1242,
        "refund_rate_bps": 635,
        "order_items": None,
    }
    request_id = str(uuid4())
    request = {"dataset_id": dataset_id, "request_id": request_id}
    created = client.post(API + "/tasks", json=request)
    assert created.status_code == 202
    assert client.post(API + "/tasks", json=request).json()["id"] == request_id
    assert client.post(API + "/tasks", json={**request, "dataset_id": "sample"}).status_code == 409

    stream = client.get(API + f"/tasks/{request_id}/events")
    assert stream.headers["content-type"].startswith("text/event-stream")
    snapshots = [
        json.loads(line.removeprefix("data: "))
        for line in stream.text.splitlines()
        if line.startswith("data: ")
    ]
    assert snapshots[-1]["status"] == "succeeded"
    assert snapshots[-1]["completed_steps"] == 3
    report = client.get(API + f"/tasks/{request_id}/report").json()
    assert report["dataset"]["id"] == dataset_id
    assert report["metrics"] == details["metrics"]
    assert report["findings"] == [
        {
            "date": "2026-12-05",
            "baseline_date": "2026-12-04",
            "revenue_cents": 8008,
            "baseline_cents": 10010,
            "order_item_diagnosis": None,
            "diagnosis": {
                "baseline_orders": 10,
                "orders": 5,
                "baseline_average_order_cents": 1001,
                "average_order_cents": 1602,
                "order_count_effect_cents": -6506,
                "average_order_value_effect_cents": 4504,
                "driver": "orders",
            },
        }
    ]
    download = client.get(API + f"/tasks/{request_id}/report.md")
    assert download.headers["content-disposition"].startswith("attachment;")
    assert "$195.45" in download.text and "2026-12-05" in download.text
    assert "订单量 −$65.06，客单价 +$45.04" in download.text


def test_seller_central_import_to_report(client: TestClient):
    imported = upload(client, b"\xef\xbb\xbf" + AMAZON_CSV)
    assert imported.status_code == 201, imported.text
    dataset = imported.json()
    assert dataset["format"] == "amazon_sales_traffic"
    assert dataset["date_from"] == "2026-12-04"
    assert upload(client, AMAZON_CSV).json()["id"] == dataset["id"]
    details = client.get(f"{API}/datasets/{dataset['id']}").json()
    assert details["metrics"] == {
        "revenue_cents": 340_000,
        "order_items": 1700,
        "orders": None,
        "refund_cents": None,
        "refund_rate_bps": None,
    }
    assert details["days"][0] == {
        "date": "2026-12-04",
        "revenue_cents": 200_000,
        "orders": None,
        "refund_cents": None,
        "order_items": 1000,
    }
    task_id = str(uuid4())
    created = client.post(f"{API}/tasks", json={"dataset_id": dataset["id"], "request_id": task_id})
    assert created.status_code == 202
    assert "succeeded" in client.get(f"{API}/tasks/{task_id}/events").text
    report = client.get(f"{API}/tasks/{task_id}/report").json()
    finding = report["findings"][0]
    assert finding["diagnosis"] is None
    assert finding["order_item_diagnosis"] == {
        "baseline_count": 1000,
        "count": 700,
        "baseline_average_cents": 200,
        "average_cents": 200,
        "count_effect_cents": -60_000,
        "average_effect_cents": 0,
        "driver": "count",
    }
    download = client.get(f"{API}/tasks/{task_id}/report.md").text
    assert "退款额 · 未提供" in download
    assert "订单项数 · 1,700 项" in download
    assert "订单项数 −$600.00，每订单项销售额 $0.00" in download


@pytest.mark.parametrize(
    "payload",
    [
        AMAZON_CSV.replace(b"Sessions", b"(Child) ASIN"),
        AMAZON_CSV.replace(b"Sessions", b"Total order items"),
        AMAZON_CSV.replace(b'"$1,400.00"', b'"EUR 1,400.00"'),
        AMAZON_CSV.replace(b"12/5/2026", b"12/4/2026"),
        AMAZON_CSV.replace(b"12/5/2026", b"12/4/2026 - 12/10/2026"),
        AMAZON_CSV.replace(b"$80.00,12", b"$80.00"),
    ],
)
def test_invalid_seller_central_file_is_rejected_atomically(client: TestClient, payload: bytes):
    assert upload(client, payload).status_code == 422
    assert [dataset["id"] for dataset in client.get(API + "/datasets").json()] == ["sample"]


@pytest.mark.parametrize(
    "orders,revenue,driver,order_effect,price_effect",
    [
        (5, 5000, "orders", -5000, 0),
        (12, 6000, "average_order_value", 1500, -5500),
        (8, 6400, "both", -1800, -1800),
        (0, 0, "insufficient_orders", None, None),
    ],
)
def test_diagnosis_effects(orders, revenue, driver, order_effect, price_effect):
    baseline = DailyPerformance("2026-12-04", 10_000, 10, 0)
    day = DailyPerformance("2026-12-05", revenue, orders, 0)
    diagnosis = diagnose_revenue_drop(baseline, day)
    assert diagnosis.driver == driver
    assert diagnosis.order_count_effect_cents == order_effect
    assert diagnosis.average_order_value_effect_cents == price_effect
    assert diagnosis.average_order_cents == (revenue // orders if orders else None)


def test_legacy_report_is_enriched_without_rewriting_storage(tmp_path: Path):
    database = tmp_path / "legacy.sqlite3"
    task_id = str(uuid4())
    with TestClient(create_app(database, allowed_hosts=("testserver",), frontend=None)) as client:
        assert (
            client.post(
                API + "/tasks", json={"dataset_id": "sample", "request_id": task_id}
            ).status_code
            == 202
        )
        assert "succeeded" in client.get(f"{API}/tasks/{task_id}/events").text

        store = SQLiteInspectionStore(database)
        with store.connection() as conn:
            conn.execute(
                "UPDATE tasks SET report = json_remove(report, '$.findings[0].diagnosis') "
                "WHERE id = ?",
                (task_id,),
            )
        assert store.get_report(task_id).findings[0].diagnosis is None

        response = client.get(f"{API}/tasks/{task_id}/report")
        finding = response.json()["findings"][0]
        assert finding["date"] == "2026-12-06"
        assert finding["diagnosis"]["baseline_orders"] == 74
        assert finding["diagnosis"]["orders"] == 62
        assert finding["diagnosis"]["driver"] == "both"
        assert "订单量与客单价均下降" in client.get(f"{API}/tasks/{task_id}/report.md").text
        assert store.get_report(task_id).findings[0].diagnosis is None


@pytest.mark.parametrize(
    "payload",
    [
        b"date,orders,revenue,refunds\n",
        HEADER,
        HEADER + b"2026-02-30,1.00,1,0\n",
        HEADER + b"2026-02-01,1.001,1,0\n",
        HEADER + b"2026-02-01,1.00,-1,0\n",
        HEADER + b"2026-02-01,1.00,1,-1\n",
        HEADER + b"2026-02-01,1.00,1,0\n2026-02-01,2.00,1,0\n",
        HEADER + b'2026-02-01,"1.00,1,0\n',
        b"\xff\xff",
    ],
)
def test_invalid_csv_is_atomic(client: TestClient, payload: bytes):
    assert upload(client, payload).status_code == 422
    assert [dataset["id"] for dataset in client.get(API + "/datasets").json()] == ["sample"]


def test_zero_revenue_and_request_boundary(client: TestClient):
    imported = upload(client, HEADER + b"2026-02-01,0,0,4.20\n").json()
    details = client.get(API + "/datasets/" + imported["id"]).json()
    assert details["metrics"]["refund_rate_bps"] is None
    assert upload(client, b"x" * (2 * 1024 * 1024 + 1)).status_code == 413
    assert (
        client.post(
            API + "/datasets?name=a",
            headers={"Content-Type": "text/csv", "Origin": "https://foreign.example"},
            content=CSV,
        ).status_code
        == 403
    )
    assert client.get(API + "/datasets", headers={"Host": "foreign.example"}).status_code == 400


def test_claim_and_restart(tmp_path: Path):
    database = tmp_path / "restart.sqlite3"
    with TestClient(create_app(database, allowed_hosts=("testserver",), frontend=None)):
        pass

    store = SQLiteInspectionStore(database)
    request_id = str(uuid4())
    assert store.create_task("sample", request_id).status == "queued"
    with ThreadPoolExecutor(max_workers=4) as threads:
        claims = list(threads.map(lambda _: store.claim_task(), range(4)))
    assert sum(task is not None for task in claims) == 1
    store.record_step(request_id, 1)
    with TestClient(create_app(database, allowed_hosts=("testserver",), frontend=None)) as client:
        assert "succeeded" in client.get(API + f"/tasks/{request_id}/events").text
        assert client.get(API + f"/tasks/{request_id}/report").status_code == 200

    with TestClient(create_app(database, allowed_hosts=("testserver",), frontend=None)) as client:
        assert client.get(API + f"/tasks/{request_id}").json()["status"] == "succeeded"


def test_upgrade_adds_format_and_preserves_existing_dataset(tmp_path: Path):
    database = tmp_path / "upgrade.sqlite3"
    with TestClient(create_app(database, allowed_hosts=("testserver",), frontend=None)) as client:
        dataset = upload(client, CSV).json()
    store = SQLiteInspectionStore(database)
    with store.connection() as conn:
        conn.execute("ALTER TABLE datasets DROP COLUMN format")
    for _ in range(2):
        with TestClient(
            create_app(database, allowed_hosts=("testserver",), frontend=None)
        ) as client:
            assert upload(client, CSV).json() == dataset
            assert len(client.get(f"{API}/datasets").json()) == 2
            assert client.get(f"{API}/datasets/{dataset['id']}").json()["dataset"] == dataset


def test_worker_failure_preserves_task(tmp_path: Path):
    class BrokenRuntime:
        def run(self, _dataset: Dataset):
            yield 1
            raise RuntimeError("broken graph")

    store = SQLiteInspectionStore(tmp_path / "failure.sqlite3")
    store.initialize()
    dataset = read_dataset("失败重试样例", CSV)
    store.save_dataset(dataset)
    request_id = str(uuid4())
    store.create_task(dataset.id, request_id)
    assert InspectionService(store, BrokenRuntime()).run_next()
    task = store.get_task(request_id)
    assert task.status == "failed"
    assert task.completed_steps == 1
    assert task.error
