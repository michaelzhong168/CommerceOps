"""Compare keyword and hybrid retrieval on pinned Amazon operating definitions."""

import argparse
import json
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from app.application.knowledge import import_knowledge, search_knowledge
from app.infrastructure.csv_import import read_dataset
from app.infrastructure.knowledge_store import SQLiteKnowledgeStore
from app.infrastructure.semantic_embedding import MultilingualEncoder
from app.infrastructure.sqlite_store import SQLiteInspectionStore

REVISION = "d2f82d9afd02b18f3ba8ac9c4773b06a3475eb01"
BASE_URL = f"https://raw.githubusercontent.com/amzn/selling-partner-api-models/{REVISION}"
SOURCES = {
    "sales": "schemas/reports/sellerSalesAndTrafficReport.json",
    "inventory": "models/fba-inventory-api-model/fbaInventory.json",
    "finance": "models/finances-api-model/finances_2024-06-19.json",
    "inbound": "models/fulfillment-inbound-api-model/fulfillmentInbound_2024-03-20.json",
    "orders": "models/orders-api-model/ordersV0.json",
}
# source, schema object, field, natural-language question
CASES = [
    ("sales", "SalesByDate", "orderedProductSales", "Product price multiplied by units sold"),
    (
        "sales",
        "SalesByDate",
        "unitsRefunded",
        "How many units were refunded during the selected period?",
    ),
    ("sales", "SalesByDate", "totalOrderItems", "一个订单买两种款式各好几件，怎样计订单项总数？"),
    ("sales", "SalesByDate", "averageSalesPerOrderItem", "Revenue per distinct ordered line item"),
    ("sales", "SalesByDate", "shippedProductSales", "按已经发货的商品计销售金额"),
    ("sales", "TrafficByDate", "buyBoxPercentage", "页面有多少比例出现加购物车入口？"),
    (
        "sales",
        "TrafficByDate",
        "sessions",
        "A shopper opens the app twice in one day. Is that two visits?",
    ),
    (
        "sales",
        "TrafficByDate",
        "unitSessionPercentage",
        "浏览商品的人数与实际购买件数之间的转化指标",
    ),
    ("inventory", "ReservedQuantity", "pendingCustomerOrderQuantity", "已被顾客订单预留的库存数量"),
    ("inventory", "ReservedQuantity", "pendingTransshipmentQuantity", "仓库之间正在调拨的存货"),
    (
        "inventory",
        "InventoryDetails",
        "fulfillableQuantity",
        "Available quantity Amazon can pick, pack and ship",
    ),
    (
        "inventory",
        "InventoryDetails",
        "inboundReceivingQuantity",
        "亚马逊仓库已收货一部分，货件中尚未入库的数量",
    ),
    (
        "inventory",
        "InventoryDetails",
        "inboundShippedQuantity",
        "Inbound goods already notified to Amazon with a tracking number",
    ),
    ("inventory", "UnfulfillableQuantity", "expiredQuantity", "已过期而不可售的库存件数"),
    (
        "finance",
        "DeferredContext",
        "maturityDate",
        "When will an Amazon deferred transaction be released?",
    ),
    ("finance", "Transaction", "postedDate", "这笔账务交易何时入账？"),
    ("finance", "Summary", "netProceeds", "财务汇总期内的净收益"),
    ("inbound", "DeliveryWindowOption", "validUntil", "送货预约备选时段什么时候失效？"),
    (
        "inbound",
        "TransportationOption",
        "shippingSolution",
        "Can sellers use their own carrier instead of Amazon partnered carrier?",
    ),
    ("orders", "Order", "FulfillmentChannel", "区分卖家自己发货与亚马逊代发的字段"),
    (
        "orders",
        "Order",
        "LatestShipDate",
        "What is the shipping deadline for a merchant fulfilled order?",
    ),
    ("orders", "OrderItem", "PromotionDiscount", "商品上的促销优惠总额"),
]


def load_sources(directory: Path) -> dict[str, dict]:
    directory.mkdir(parents=True, exist_ok=True)
    results = {}
    for kind, relative in SOURCES.items():
        file = directory / Path(relative).name
        if not file.is_file():
            subprocess.run(
                [
                    "curl",
                    "-fLsS",
                    "--connect-timeout",
                    "7",
                    "--max-time",
                    "30",
                    f"{BASE_URL}/{relative}",
                    "--output",
                    str(file),
                ],
                check=True,
            )
        results[kind] = json.loads(file.read_text())
    return results


def run(model: Path, directory: Path) -> None:
    sources = load_sources(directory)
    encoder = MultilingualEncoder(model)
    with TemporaryDirectory(prefix="commerceops-knowledge-eval-") as work:
        database = SQLiteInspectionStore(Path(work) / "workspace.sqlite3")
        database.initialize()
        dataset = read_dataset("评测", b"date,revenue,orders,refunds\n2026-12-01,1,1,0\n")
        database.save_dataset(dataset)
        keyword = SQLiteKnowledgeStore(database)
        hybrid = SQLiteKnowledgeStore(database, encoder)
        hybrid.initialize()
        expected: dict[str, str] = {}
        for kind, definition, key, _query in CASES:
            item = sources[kind]["definitions"][definition]["properties"][key]
            first_party = item["description"].strip()
            filename = f"{kind}-{definition}-{key}.md"
            reference = f"{BASE_URL}/{SOURCES[kind]}#/definitions/{definition}/properties/{key}"
            source = f"# {definition} · {key}\n{first_party}\n\nSource: {reference}\n"
            doc = import_knowledge(hybrid, dataset.id, filename, source.encode())
            expected[filename] = doc.id
        while hybrid.index_batch():
            pass
        index = hybrid.index_status(dataset.id)
        assert index.total_chunks and index.indexed_chunks == index.total_chunks

        modes = {"keyword": keyword, "hybrid": hybrid}
        scores: dict[str, list[int | None]] = {mode: [] for mode in modes}
        for kind, definition, key, query in CASES:
            filename = f"{kind}-{definition}-{key}.md"
            ranks = []
            for mode, retriever in modes.items():
                results = search_knowledge(retriever, dataset.id, query, 5)
                assert results.mode == mode
                rank = next(
                    (
                        i
                        for i, hit in enumerate(results.hits, 1)
                        if hit.document_id == expected[filename]
                    ),
                    None,
                )
                scores[mode].append(rank)
                ranks.append(rank)
                if rank is not None:
                    hit = results.hits[rank - 1]
                    document = retriever.get_source(dataset.id, hit.document_id)
                    cited = document.text.splitlines(keepends=True)[hit.line_from - 1 : hit.line_to]
                    assert hit.text == "".join(cited)
            if ranks[1] is None or ranks[1] > 3:
                print(f"Outside hybrid top 3: {query} → {key} {ranks}")
        total = len(CASES)
        for mode, ranks in scores.items():
            recall = sum(rank is not None and rank <= 3 for rank in ranks)
            top_one = sum(rank == 1 for rank in ranks)
            mrr = sum(1 / rank for rank in ranks if rank) / total
            print(f"{mode}: top1={top_one}/{total} recall@3={recall}/{total} mrr@5={mrr:.3f}")
        hybrid_recall = sum(rank is not None and rank <= 3 for rank in scores["hybrid"])
        assert hybrid_recall >= 20
        assert hybrid_recall > sum(rank is not None and rank <= 3 for rank in scores["keyword"])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model-dir", type=Path, required=True)
    parser.add_argument("--source-dir", type=Path, required=True)
    arguments = parser.parse_args()
    run(arguments.model_dir, arguments.source_dir)
