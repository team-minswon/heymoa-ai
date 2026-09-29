"""공개·합성 corpus만 외부 embedding provider에서 비교합니다."""

import hashlib
import math
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any, Literal

import httpx

from benchmarks.retrieval.corpus import CandidateDocument, RetrievalCase

__all__ = ["MODEL_ARMS", "EmbeddingArm", "EmbeddingResult", "embed_and_rank"]

InputRole = Literal["query", "document"]
InputTransform = Callable[[str, InputRole], str]


@dataclass(frozen=True, slots=True)
class EmbeddingArm:
    name: str
    model: str
    transform: InputTransform
    price_per_input_token_usd: float
    query_input_type: str | None = None
    document_input_type: str | None = None


@dataclass(frozen=True, slots=True)
class EmbeddingResult:
    rankings: tuple[tuple[str, ...], ...]
    dimensions: int
    input_tokens: int
    request_count: int
    elapsed_ms: float
    input_sha256: str


def _raw(value: str, _: InputRole) -> str:
    return value


def _e5(value: str, role: InputRole) -> str:
    return f"{'query' if role == 'query' else 'passage'}: {value}"


def _qwen(value: str, role: InputRole) -> str:
    if role == "document":
        return value
    instruction = "주어진 회의 발화와 의미상 관련된 기존 명제를 검색하세요."
    return f"Instruct: {instruction}\nQuery: {value}"


MODEL_ARMS = (
    EmbeddingArm("openai-small", "openai/text-embedding-3-small", _raw, 0.00000002),
    EmbeddingArm("openai-large", "openai/text-embedding-3-large", _raw, 0.00000013),
    EmbeddingArm("multilingual-e5-large", "intfloat/multilingual-e5-large", _e5, 0.00000001),
    EmbeddingArm("bge-m3", "baai/bge-m3", _raw, 0.00000001),
    EmbeddingArm("qwen3-embedding-8b", "qwen/qwen3-embedding-8b", _qwen, 0.00000001),
    EmbeddingArm(
        "gemini-embedding-001",
        "google/gemini-embedding-001",
        _raw,
        0.00000015,
        "RETRIEVAL_QUERY",
        "RETRIEVAL_DOCUMENT",
    ),
    EmbeddingArm(
        "voyage-4-large", "voyageai/voyage-4-large", _raw, 0.00000012, "query", "document"
    ),
)


def embed_and_rank(
    client: httpx.Client,
    arm: EmbeddingArm,
    cases: Sequence[RetrievalCase],
    documents: Sequence[CandidateDocument],
    *,
    batch_size: int = 128,
) -> EmbeddingResult:
    """같은 provider 응답에서 cosine ranking과 최소 재현 영수증을 만듭니다."""
    started = time.perf_counter()
    document_inputs = tuple(arm.transform(item.text, "document") for item in documents)
    query_inputs = tuple(arm.transform(item.query, "query") for item in cases)
    document_vectors, document_tokens = _embed_batches(
        client, arm, document_inputs, "document", batch_size
    )
    query_vectors, query_tokens = _embed_batches(client, arm, query_inputs, "query", batch_size)
    _validate_dimensions(document_vectors, query_vectors)
    rankings = tuple(
        _rank(query_vector, document_vectors, documents) for query_vector in query_vectors
    )
    return EmbeddingResult(
        rankings,
        len(document_vectors[0]),
        document_tokens + query_tokens,
        math.ceil(len(document_inputs) / batch_size) + math.ceil(len(query_inputs) / batch_size),
        (time.perf_counter() - started) * 1000,
        _input_digest(arm, document_inputs, query_inputs),
    )


def _embed_batches(
    client: httpx.Client,
    arm: EmbeddingArm,
    inputs: tuple[str, ...],
    role: InputRole,
    batch_size: int,
) -> tuple[list[list[float]], int]:
    vectors: list[list[float]] = []
    tokens = 0
    for offset in range(0, len(inputs), batch_size):
        payload: dict[str, Any] = {
            "model": arm.model,
            "input": inputs[offset : offset + batch_size],
        }
        input_type = arm.query_input_type if role == "query" else arm.document_input_type
        if input_type is not None:
            payload["input_type"] = input_type
        response = client.post("/api/v1/embeddings", json=payload)
        response.raise_for_status()
        body = response.json()
        ordered = sorted(body["data"], key=lambda item: item["index"])
        vectors.extend([item["embedding"] for item in ordered])
        usage = body.get("usage", {})
        tokens += int(usage.get("prompt_tokens", usage.get("total_tokens", 0)))
    if len(vectors) != len(inputs):
        raise ValueError("embedding provider가 입력 수와 다른 vector 수를 반환했습니다")
    return vectors, tokens


def _validate_dimensions(
    documents: Sequence[Sequence[float]], queries: Sequence[Sequence[float]]
) -> None:
    if not documents or not queries or not documents[0]:
        raise ValueError("embedding vector가 비었습니다")
    dimensions = len(documents[0])
    if any(len(item) != dimensions for item in (*documents, *queries)):
        raise ValueError("embedding vector 차원이 일정하지 않습니다")


def _rank(
    query: Sequence[float],
    vectors: Sequence[Sequence[float]],
    documents: Sequence[CandidateDocument],
) -> tuple[str, ...]:
    scored = zip(documents, (_cosine(query, vector) for vector in vectors), strict=True)
    return tuple(
        item.candidate_id
        for item, _ in sorted(scored, key=lambda row: (-row[1], row[0].candidate_id))
    )


def _cosine(left: Sequence[float], right: Sequence[float]) -> float:
    denominator = math.sqrt(sum(value * value for value in left)) * math.sqrt(
        sum(value * value for value in right)
    )
    return (
        sum(a * b for a, b in zip(left, right, strict=True)) / denominator if denominator else 0.0
    )


def _input_digest(arm: EmbeddingArm, documents: tuple[str, ...], queries: tuple[str, ...]) -> str:
    digest = hashlib.sha256()
    for value in (arm.model, *documents, *queries):
        encoded = value.encode()
        digest.update(len(encoded).to_bytes(8, "big"))
        digest.update(encoded)
    return digest.hexdigest()
