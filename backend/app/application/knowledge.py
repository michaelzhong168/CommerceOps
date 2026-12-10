from hashlib import sha256
from pathlib import PurePath
from typing import Final, Protocol

from app.domain.knowledge import (
    MAX_QUERY_CHARS,
    MAX_SEARCH_HITS,
    InvalidKnowledge,
    KnowledgeChunk,
    KnowledgeDocument,
    KnowledgeHit,
    KnowledgeIndex,
    KnowledgeResults,
    KnowledgeSource,
    SearchMode,
    split_chunks,
    tokens,
    unique_terms,
)

MAX_DOCUMENT_BYTES: Final = 512 * 1024


class KnowledgeReader(Protocol):
    def search(
        self, dataset_id: str, phrase: str, terms: list[str], limit: int
    ) -> tuple[list[KnowledgeHit], SearchMode]: ...


class SemanticEncoder(Protocol):
    revision: str

    def passages(self, texts: list[str]) -> list[bytes]: ...
    def query(self, text: str) -> bytes: ...


def search_knowledge(
    store: KnowledgeReader, dataset_id: str, query: str, limit: int = 6
) -> KnowledgeResults:
    query = query.strip()
    if not 1 <= len(query) <= MAX_QUERY_CHARS:
        raise InvalidKnowledge(f"请输入 1 至 {MAX_QUERY_CHARS} 个字符。")
    if not 1 <= limit <= MAX_SEARCH_HITS:
        raise InvalidKnowledge(f"每次最多返回 {MAX_SEARCH_HITS} 个片段。")
    terms = unique_terms(tokens(query))[:32]
    if not terms:
        raise InvalidKnowledge("请输入包含文字或数字的关键词。")
    hits, mode = store.search(dataset_id, query, terms, limit)
    return KnowledgeResults(dataset_id, query, hits, mode)


class KnowledgeStore(KnowledgeReader, Protocol):
    def index_status(self, dataset_id: str) -> KnowledgeIndex: ...
    def list_documents(self, dataset_id: str) -> list[KnowledgeDocument]: ...
    def get_source(self, dataset_id: str, document_id: str) -> KnowledgeSource: ...
    def save_document(
        self, dataset_id: str, document_id: str, name: str, text: str, chunks: list[KnowledgeChunk]
    ) -> KnowledgeDocument: ...
    def delete_document(self, dataset_id: str, document_id: str) -> None: ...


def import_knowledge(
    store: KnowledgeStore, dataset_id: str, name: str, content: bytes
) -> KnowledgeDocument:
    if PurePath(name).suffix.casefold() not in {".txt", ".md", ".markdown"}:
        raise InvalidKnowledge("请选择 TXT 或 Markdown 文件。")
    if len(content) > MAX_DOCUMENT_BYTES:
        raise InvalidKnowledge("资料文件不能超过 512 KiB。")
    try:
        text = content.decode("utf-8-sig").replace("\r\n", "\n").replace("\r", "\n")
    except UnicodeError as error:
        raise InvalidKnowledge("请选择 UTF-8 编码的资料。") from error
    if not text.strip() or any(ord(char) < 32 and char not in "\n\t" for char in text):
        raise InvalidKnowledge("资料为空或包含无效的文本字符。")

    document_id = sha256(f"{dataset_id}\0{name}\0{text}".encode()).hexdigest()
    return store.save_document(dataset_id, document_id, name, text, list(split_chunks(text)))
