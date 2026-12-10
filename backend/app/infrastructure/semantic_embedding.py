"""Local, versioned multilingual text embeddings for knowledge retrieval."""

import os
import sys
from collections.abc import Iterable
from heapq import nlargest
from pathlib import Path
from threading import Lock

import numpy as np
from onnxruntime import InferenceSession, SessionOptions, disable_telemetry_events  # type: ignore[import-untyped]
from tokenizers import Tokenizer

MODEL_DIRECTORY = "multilingual-e5-small"
MODEL_REVISION = "e5-small-int8-761b726d-mean-pool-v1"
MODEL_FILES = ("model_quantized.onnx", "tokenizer.json")
VECTOR_DTYPE = np.dtype("<f4")
VECTOR_SIZE = 384
MIN_SIMILARITY = 0.73


class MultilingualEncoder:
    revision = MODEL_REVISION

    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.lock = Lock()
        self.runtime: tuple[Tokenizer, InferenceSession] | None = None

    def passages(self, texts: list[str]) -> list[bytes]:
        return self.encode(["passage: " + text for text in texts])

    def query(self, text: str) -> bytes:
        return self.encode(["query: " + text])[0]

    def encode(self, texts: list[str]) -> list[bytes]:
        if not texts:
            return []
        with self.lock:
            if self.runtime is None:
                tokenizer = Tokenizer.from_file(str(self.directory / MODEL_FILES[1]))
                tokenizer.enable_truncation(max_length=512, stride=0)
                pad_id = tokenizer.token_to_id("<pad>")
                if pad_id is None:
                    raise ValueError("The embedding tokenizer is missing its padding token.")
                tokenizer.enable_padding(pad_id=pad_id, pad_token="<pad>")
                options = SessionOptions()
                disable_telemetry_events()
                options.intra_op_num_threads = 2
                options.inter_op_num_threads = 1
                session = InferenceSession(
                    str(self.directory / MODEL_FILES[0]),
                    options,
                    providers=["CPUExecutionProvider"],
                )
                self.runtime = tokenizer, session
            tokenizer, session = self.runtime
            encoded = tokenizer.encode_batch(texts)
            mask = np.asarray([item.attention_mask for item in encoded], dtype=np.int64)
            features = {
                "input_ids": np.asarray([item.ids for item in encoded], dtype=np.int64),
                "attention_mask": mask,
                "token_type_ids": np.asarray([item.type_ids for item in encoded], dtype=np.int64),
            }
            inputs = {item.name: features[item.name] for item in session.get_inputs()}
            hidden = np.asarray(session.run(["last_hidden_state"], inputs)[0], dtype=VECTOR_DTYPE)
            pooled = (hidden * mask[..., None]).sum(axis=1) / mask.sum(axis=1)[:, None]
            norms = np.linalg.norm(pooled, axis=1, keepdims=True)
            if (
                pooled.shape != (len(texts), VECTOR_SIZE)
                or not np.isfinite(pooled).all()
                or (norms == 0).any()
            ):
                raise ValueError("Invalid output from the local embedding model.")
            return [item.tobytes() for item in (pooled / norms).astype(VECTOR_DTYPE)]


def local_encoder() -> MultilingualEncoder | None:
    configured = os.environ.get("COMMERCEOPS_EMBEDDING_DIR")
    resources = Path(sys.executable).resolve().parents[2]
    directory = (
        Path(configured).expanduser() if configured else resources / "models" / MODEL_DIRECTORY
    )
    if all((directory / name).is_file() for name in MODEL_FILES):
        return MultilingualEncoder(directory)
    return None


def semantic_ranks(query: bytes, vectors: Iterable[tuple[int, bytes]], limit: int) -> list[int]:
    embedding = np.frombuffer(query, dtype=VECTOR_DTYPE)
    scores = (
        (float(np.dot(embedding, np.frombuffer(vector, dtype=VECTOR_DTYPE))), -chunk_id)
        for chunk_id, vector in vectors
    )
    return [-chunk_id for score, chunk_id in nlargest(limit, scores) if score >= MIN_SIMILARITY]


def fuse_ranks(keyword: list[int], semantic: list[int], limit: int) -> list[int]:
    scores: dict[int, float] = {}
    for ranking in (keyword, semantic):
        for position, chunk_id in enumerate(ranking, 1):
            scores[chunk_id] = scores.get(chunk_id, 0) + 1 / (20 + position)
    return sorted(scores, key=lambda chunk_id: (-scores[chunk_id], chunk_id))[:limit]
