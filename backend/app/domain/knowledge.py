import re
import unicodedata
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Literal

CHUNK_CHARS = 850
MAX_QUERY_CHARS = 160
MAX_SEARCH_HITS = 20
SearchMode = Literal["keyword", "hybrid"]
HAN = re.compile(r"([\u3400-\u9fff\U00020000-\U0002fa1f]+)")
WORD = re.compile(r"[^\W_]+")


class InvalidKnowledge(ValueError):
    pass


@dataclass(frozen=True)
class KnowledgeDocument:
    id: str
    name: str
    created_at: str


@dataclass(frozen=True)
class KnowledgeSource:
    document: KnowledgeDocument
    text: str


@dataclass(frozen=True)
class KnowledgeChunk:
    line_from: int
    line_to: int
    text: str


@dataclass(frozen=True)
class KnowledgeHit:
    document_id: str
    name: str
    line_from: int
    line_to: int
    text: str


@dataclass(frozen=True)
class KnowledgeResults:
    dataset_id: str
    query: str
    hits: list[KnowledgeHit]
    mode: SearchMode


@dataclass(frozen=True)
class KnowledgeIndex:
    model_available: bool
    indexed_chunks: int
    total_chunks: int


def normalize(value: str) -> str:
    return unicodedata.normalize("NFKC", value).casefold()


def tokens(text: str, *, index: bool = False) -> Iterator[str]:
    for position, part in enumerate(HAN.split(normalize(text))):
        if position % 2 == 0:
            yield from WORD.findall(part)
        else:
            if index or len(part) == 1:
                yield from part
            yield from (a + b for a, b in zip(part, part[1:], strict=False))


def split_chunks(text: str) -> Iterator[KnowledgeChunk]:
    pieces: list[str] = []
    first = last = size = 0
    lines = text.split("\n")
    for line_number, line in enumerate(lines, 1):
        if line_number < len(lines):
            line += "\n"
        for offset in range(0, len(line), CHUNK_CHARS):
            segment = line[offset : offset + CHUNK_CHARS]
            heading = offset == 0 and line.startswith(("# ", "## ", "### "))
            if pieces and (heading or size + len(segment) > CHUNK_CHARS):
                yield KnowledgeChunk(first, last, "".join(pieces))
                pieces, size = [], 0
            if not pieces:
                if not segment.strip():
                    continue
                first = line_number
            pieces.append(segment)
            size += len(segment)
            last = line_number
    if pieces:
        yield KnowledgeChunk(first, last, "".join(pieces))


def unique_terms(terms: Iterable[str]) -> list[str]:
    return list(dict.fromkeys(terms))
