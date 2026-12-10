import struct
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.application.knowledge import import_knowledge, search_knowledge
from app.domain.knowledge import CHUNK_CHARS, split_chunks
from app.infrastructure.csv_import import read_dataset
from app.infrastructure.knowledge_store import SQLiteKnowledgeStore
from app.infrastructure.sqlite_store import SQLiteInspectionStore
from app.main import create_app

SAMPLE = "/api/v1/datasets/sample/knowledge"
DOCUMENTS = {
    "退款操作手册.md": (
        "# 退款金额核对\n区分退款金额与退款件数。使用 Payments 报表按交易日期核对金额。\n\n"
        "## Seller Central\n日销售与流量报表暂时没有退款金额。"
    ),
    "库存应急流程.md": (
        "# 断货处理\n核对可售库存和在途补货，区分库存不足与商品不可售。\n\n"
        "## 补货通知\n补货时间变更时，告知运营人员更新计划。"
    ),
    "Amazon sales definitions.txt": (
        "Ordered Product Sales and Total Order Items\n"
        "Count each order item separately. Sales per order item equals sales divided by items."
    ),
    "Inbound inventory.txt": (
        "Inbound shipment verification\n"
        "Inspect cartons at receiving and record damaged cartons before replenishment."
    ),
}


@pytest.fixture
def client(tmp_path: Path):
    app = create_app(tmp_path / "knowledge.sqlite3", allowed_hosts=("testserver",), frontend=None)
    with TestClient(app) as client:
        yield client


def upload(client: TestClient, name: str, content: str, scope: str = SAMPLE):
    return client.post(
        scope + "/documents",
        params={"name": name},
        headers={"Content-Type": "text/plain"},
        content=content.encode(),
    )


@pytest.mark.parametrize(
    "query,expected",
    [
        ("退款金额", "退款操作手册.md"),
        ("退款件数", "退款操作手册.md"),
        ("Payments", "退款操作手册.md"),
        ("断货", "库存应急流程.md"),
        ("在途补货", "库存应急流程.md"),
        ("补货通知", "库存应急流程.md"),
        ("TOTAL ORDER ITEMS", "Amazon sales definitions.txt"),
        ("Sales per order item", "Amazon sales definitions.txt"),
        ("inbound shipment", "Inbound inventory.txt"),
        ("damaged cartons", "Inbound inventory.txt"),
    ],
)
def test_retrieval_baseline(client: TestClient, query: str, expected: str):
    for name, content in DOCUMENTS.items():
        assert upload(client, name, content).status_code == 201
    result = client.get(SAMPLE + "/search", params={"q": query, "limit": 3}).json()
    first = result["hits"][0]
    assert first["name"] == expected
    source = client.get(SAMPLE + "/documents/" + first["document_id"]).json()
    lines = source["text"].splitlines(keepends=True)
    assert first["text"] == "".join(lines[first["line_from"] - 1 : first["line_to"]])


def test_scope_deduplication_and_removal(client: TestClient):
    uploaded = upload(client, "notes.md", "独家暗号 SecretKey")
    assert uploaded.status_code == 201
    doc = uploaded.json()
    assert upload(client, "notes.md", "独家暗号 SecretKey").json() == doc
    assert client.get(SAMPLE + "/documents").json() == [doc]

    another = client.post(
        "/api/v1/datasets?name=another.csv",
        headers={"Content-Type": "text/csv"},
        content=b"date,revenue,orders,refunds\n2026-12-04,500,5,3\n",
    ).json()
    other = f"/api/v1/datasets/{another['id']}/knowledge"
    assert client.get(other + "/search", params={"q": "SecretKey"}).json()["hits"] == []
    assert client.get(other + "/documents/" + doc["id"]).status_code == 404
    assert client.delete(other + "/documents/" + doc["id"]).status_code == 404
    assert client.get(SAMPLE + "/search", params={"q": 'SecretKey" OR ])'}).json()["hits"]
    assert (
        client.delete(
            SAMPLE + "/documents/" + doc["id"], headers={"Origin": "https://other.example"}
        ).status_code
        == 403
    )
    assert client.delete(SAMPLE + "/documents/" + doc["id"]).status_code == 204
    assert client.get(SAMPLE + "/documents").json() == []
    assert client.get(SAMPLE + "/search", params={"q": "SecretKey"}).json()["hits"] == []


def test_invalid_input_and_verbatim_chunks(client: TestClient):
    assert upload(client, "notes.pdf", "wrong type").status_code == 422
    assert upload(client, "empty.txt", " \n").status_code == 422
    assert upload(client, "large.txt", "a" * (512 * 1024 + 1)).status_code == 413
    assert client.get(SAMPLE + "/search", params={"q": "[]!"}).status_code == 422
    text = "# Title\n" + "中" * (CHUNK_CHARS + 1) + "\nend"
    chunks = list(split_chunks(text))
    assert "".join(chunk.text for chunk in chunks) == text
    assert max(len(chunk.text) for chunk in chunks) <= CHUNK_CHARS
    assert chunks[0].line_from == 1 and chunks[-1].line_to == 3


class FixedEncoder:
    revision = "fixed-test-model"

    @staticmethod
    def vector(index: int) -> bytes:
        return struct.pack("<384f", *(float(position == index) for position in range(384)))

    def passages(self, texts: list[str]) -> list[bytes]:
        return [self.vector(0 if "Warehouse" in text else 1) for text in texts]

    def query(self, text: str) -> bytes:
        return self.vector(0)


def test_hybrid_indexes_existing_documents_and_respects_dataset(tmp_path: Path):
    workspace = SQLiteInspectionStore(tmp_path / "workspace.sqlite3")
    workspace.initialize()
    csv = b"date,revenue,orders,refunds\n2026-12-10,10,1,0\n"
    selected = read_dataset("selected", csv)
    other = read_dataset("other", csv)
    workspace.save_dataset(selected)
    workspace.save_dataset(other)
    original = SQLiteKnowledgeStore(workspace)
    original.initialize()
    primary = import_knowledge(original, selected.id, "inbound.md", b"# Warehouse delivery")
    import_knowledge(original, selected.id, "billing.md", b"# Refunds")
    import_knowledge(original, other.id, "another.md", b"# Warehouse delivery")

    updated = SQLiteKnowledgeStore(workspace, FixedEncoder())
    assert updated.index_status(selected.id).indexed_chunks == 0
    assert search_knowledge(updated, selected.id, "物流到货").mode == "keyword"
    assert updated.index_batch()
    assert not updated.index_batch()
    assert updated.index_status(selected.id).indexed_chunks == 2
    result = search_knowledge(updated, selected.id, "物流到货")
    assert result.mode == "hybrid"
    assert [hit.document_id for hit in result.hits] == [primary.id]

    updated.delete_document(selected.id, primary.id)
    assert updated.index_status(selected.id).indexed_chunks == 1
    assert search_knowledge(updated, selected.id, "物流到货").hits == []


def test_index_batch_does_not_attach_an_old_vector_to_reused_row(tmp_path: Path):
    workspace = SQLiteInspectionStore(tmp_path / "workspace.sqlite3")
    workspace.initialize()
    dataset = read_dataset("selected", b"date,revenue,orders,refunds\n2026-12-10,10,1,0\n")
    workspace.save_dataset(dataset)
    keyword = SQLiteKnowledgeStore(workspace)
    keyword.initialize()
    old = import_knowledge(keyword, dataset.id, "inbound.md", b"Warehouse delivery")

    class ChangesDuringInference(FixedEncoder):
        def passages(self, texts: list[str]) -> list[bytes]:
            keyword.delete_document(dataset.id, old.id)
            import_knowledge(keyword, dataset.id, "billing.md", b"Refunds")
            return super().passages(texts)

    updating = SQLiteKnowledgeStore(workspace, ChangesDuringInference())
    assert updating.index_batch()
    assert updating.index_status(dataset.id).indexed_chunks == 0
    assert search_knowledge(updating, dataset.id, "物流到货").hits == []
