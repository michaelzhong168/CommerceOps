import logging
import sqlite3
from itertools import chain

from app.application.inspection import ResourceMissing
from app.application.knowledge import SemanticEncoder
from app.domain.knowledge import (
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeHit,
    KnowledgeIndex,
    KnowledgeSource,
    SearchMode,
    normalize,
    tokens,
)
from app.infrastructure.semantic_embedding import fuse_ranks, semantic_ranks
from app.infrastructure.sqlite_store import SQLiteInspectionStore, now

LOG = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS knowledge_documents (
    id TEXT PRIMARY KEY,
    dataset_id TEXT NOT NULL REFERENCES datasets(id),
    name TEXT NOT NULL,
    created_at TEXT NOT NULL,
    text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS knowledge_documents_dataset
    ON knowledge_documents(dataset_id, created_at);
CREATE TABLE IF NOT EXISTS knowledge_chunks (
    id INTEGER PRIMARY KEY,
    document_id TEXT NOT NULL REFERENCES knowledge_documents(id) ON DELETE CASCADE,
    line_from INTEGER NOT NULL,
    line_to INTEGER NOT NULL,
    text TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS knowledge_chunks_document ON knowledge_chunks(document_id);
CREATE VIRTUAL TABLE IF NOT EXISTS knowledge_fts USING fts5(title, body);
CREATE TABLE IF NOT EXISTS knowledge_embeddings (
    chunk_id INTEGER PRIMARY KEY REFERENCES knowledge_chunks(id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    vector BLOB NOT NULL CHECK(length(vector) = 1536)
);
"""


class SQLiteKnowledgeStore:
    def __init__(
        self, workspace: SQLiteInspectionStore, encoder: SemanticEncoder | None = None
    ) -> None:
        self.workspace = workspace
        self.encoder = encoder

    def initialize(self) -> None:
        with self.workspace.connection() as conn:
            conn.executescript(SCHEMA)

    @staticmethod
    def require_dataset(conn: sqlite3.Connection, dataset_id: str) -> None:
        if not conn.execute("SELECT 1 FROM datasets WHERE id = ?", (dataset_id,)).fetchone():
            raise ResourceMissing("数据集不存在。")

    def list_documents(self, dataset_id: str) -> list[KnowledgeDocument]:
        with self.workspace.connection() as conn:
            self.require_dataset(conn, dataset_id)
            rows = conn.execute(
                """SELECT id, name, created_at FROM knowledge_documents WHERE dataset_id = ?
                   ORDER BY created_at DESC, id DESC""",
                (dataset_id,),
            )
            return [KnowledgeDocument(**dict(row)) for row in rows]

    def get_source(self, dataset_id: str, document_id: str) -> KnowledgeSource:
        with self.workspace.connection() as conn:
            row = conn.execute(
                """SELECT id, name, created_at, text FROM knowledge_documents
                   WHERE id = ? AND dataset_id = ?""",
                (document_id, dataset_id),
            ).fetchone()
        if row is None:
            raise ResourceMissing("当前数据集中没有这份资料。")
        return KnowledgeSource(
            KnowledgeDocument(row["id"], row["name"], row["created_at"]), row["text"]
        )

    def save_document(
        self, dataset_id: str, document_id: str, name: str, text: str, chunks: list[KnowledgeChunk]
    ) -> KnowledgeDocument:
        with self.workspace.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            self.require_dataset(conn, dataset_id)
            summary = conn.execute(
                """INSERT INTO knowledge_documents(id, dataset_id, name, created_at, text)
                   VALUES (?, ?, ?, ?, ?) ON CONFLICT(id) DO NOTHING
                   RETURNING id, name, created_at""",
                (document_id, dataset_id, name, now(), text),
            ).fetchone()
            if summary is None:
                row = conn.execute(
                    """SELECT id, name, created_at FROM knowledge_documents
                       WHERE id = ? AND dataset_id = ?""",
                    (document_id, dataset_id),
                ).fetchone()
                return KnowledgeDocument(**dict(row))
            title = " ".join(tokens(name, index=True))
            for chunk in chunks:
                rowid = conn.execute(
                    """INSERT INTO knowledge_chunks(document_id, line_from, line_to, text)
                       VALUES (?, ?, ?, ?)""",
                    (document_id, chunk.line_from, chunk.line_to, chunk.text),
                ).lastrowid
                conn.execute(
                    "INSERT INTO knowledge_fts(rowid, title, body) VALUES (?, ?, ?)",
                    (rowid, title, " ".join(tokens(chunk.text, index=True))),
                )
            return KnowledgeDocument(**dict(summary))

    def delete_document(self, dataset_id: str, document_id: str) -> None:
        with self.workspace.connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """DELETE FROM knowledge_fts WHERE rowid IN (
                       SELECT c.id FROM knowledge_chunks c JOIN knowledge_documents d
                       ON d.id = c.document_id WHERE d.id = ? AND d.dataset_id = ?
                   )""",
                (document_id, dataset_id),
            )
            deleted = conn.execute(
                "DELETE FROM knowledge_documents WHERE id = ? AND dataset_id = ?",
                (document_id, dataset_id),
            )
            if not deleted.rowcount:
                raise ResourceMissing("当前数据集中没有这份资料。")

    def index_status(self, dataset_id: str) -> KnowledgeIndex:
        model = self.encoder.revision if self.encoder else ""
        with self.workspace.connection() as conn:
            self.require_dataset(conn, dataset_id)
            row = conn.execute(
                """SELECT count(e.chunk_id) AS indexed, count(*) AS total
                   FROM knowledge_chunks c JOIN knowledge_documents d ON d.id = c.document_id
                   LEFT JOIN knowledge_embeddings e ON e.chunk_id = c.id AND e.model = ?
                   WHERE d.dataset_id = ?""",
                (model, dataset_id),
            ).fetchone()
        return KnowledgeIndex(self.encoder is not None, row["indexed"], row["total"])

    def index_batch(self) -> bool:
        if self.encoder is None:
            return False
        model = self.encoder.revision
        with self.workspace.connection() as conn:
            pending = conn.execute(
                """SELECT c.id, c.document_id, c.text, d.name
                   FROM knowledge_chunks c JOIN knowledge_documents d ON d.id = c.document_id
                   LEFT JOIN knowledge_embeddings e ON e.chunk_id = c.id AND e.model = ?
                   WHERE e.chunk_id IS NULL ORDER BY c.id LIMIT 8""",
                (model,),
            ).fetchall()
        if not pending:
            return False
        vectors = self.encoder.passages([f"{row['name']}\n{row['text']}" for row in pending])
        with self.workspace.connection() as conn:
            conn.executemany(
                """INSERT INTO knowledge_embeddings(chunk_id, model, vector)
                   SELECT id, ?, ? FROM knowledge_chunks WHERE id = ? AND document_id = ?
                   ON CONFLICT(chunk_id) DO UPDATE
                   SET model = excluded.model, vector = excluded.vector""",
                [
                    (model, vector, row["id"], row["document_id"])
                    for row, vector in zip(pending, vectors, strict=True)
                ],
            )
        return True

    def search(
        self, dataset_id: str, phrase: str, terms: list[str], limit: int
    ) -> tuple[list[KnowledgeHit], SearchMode]:
        expression = " OR ".join(f'"{term}"' for term in terms)
        exact = normalize(phrase)
        candidates = limit * 4
        mode: SearchMode = "keyword"
        with self.workspace.connection() as conn:
            conn.execute("BEGIN")
            self.require_dataset(conn, dataset_id)
            keyword_ids = [
                row["id"]
                for row in conn.execute(
                    """SELECT c.id
                   FROM knowledge_fts
                   JOIN knowledge_chunks c ON c.id = knowledge_fts.rowid
                   JOIN knowledge_documents d ON d.id = c.document_id
                   WHERE knowledge_fts MATCH ? AND d.dataset_id = ?
                   ORDER BY CASE
                       WHEN instr(lower(d.name), ?) > 0 THEN 0
                       WHEN instr(lower(c.text), ?) > 0 THEN 1
                       ELSE 2 END,
                       bm25(knowledge_fts, 3.0, 1.0), c.id
                   LIMIT ?""",
                    (expression, dataset_id, exact, exact, candidates),
                )
            ]
            chosen = keyword_ids[:limit]
            if self.encoder is not None:
                vectors = conn.execute(
                    """SELECT e.chunk_id, e.vector FROM knowledge_embeddings e
                       JOIN knowledge_chunks c ON c.id = e.chunk_id
                       JOIN knowledge_documents d ON d.id = c.document_id
                       WHERE d.dataset_id = ? AND e.model = ?""",
                    (dataset_id, self.encoder.revision),
                )
                if (first := vectors.fetchone()) is not None:
                    try:
                        query_vector = self.encoder.query(phrase)
                        semantic_ids = semantic_ranks(
                            query_vector,
                            ((row["chunk_id"], row["vector"]) for row in chain((first,), vectors)),
                            candidates,
                        )
                        chosen = fuse_ranks(keyword_ids, semantic_ids, limit)
                        mode = "hybrid"
                    except Exception:
                        LOG.exception("Local semantic search failed; returning keyword results")
            if not chosen:
                return [], mode
            placeholders = ", ".join("?" for _ in chosen)
            rows = conn.execute(
                f"""SELECT c.id, d.id AS document_id, d.name, c.line_from, c.line_to, c.text
                    FROM knowledge_chunks c JOIN knowledge_documents d ON d.id = c.document_id
                    WHERE d.dataset_id = ? AND c.id IN ({placeholders})""",
                (dataset_id, *chosen),
            )
            by_id = {
                row["id"]: KnowledgeHit(
                    row["document_id"], row["name"], row["line_from"], row["line_to"], row["text"]
                )
                for row in rows
            }
        return [by_id[chunk_id] for chunk_id in chosen], mode
