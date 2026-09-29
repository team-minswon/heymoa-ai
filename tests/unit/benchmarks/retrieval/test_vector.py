import json

import httpx
import pytest

from benchmarks.retrieval.corpus import CandidateDocument, RetrievalCase
from benchmarks.retrieval.vector import MODEL_ARMS, embed_and_rank


def _client(vectors: list[list[float]]) -> tuple[httpx.Client, list[dict[str, object]]]:
    calls: list[dict[str, object]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        calls.append(payload)
        count = len(payload["input"])
        selected = vectors[:count]
        del vectors[:count]
        return httpx.Response(
            200,
            json={
                "data": [
                    {"index": index, "embedding": vector} for index, vector in enumerate(selected)
                ],
                "usage": {"prompt_tokens": count * 2},
            },
        )

    transport = httpx.MockTransport(respond)
    return httpx.Client(transport=transport, base_url="https://provider.test"), calls


def test_e5는_query와_document_prefix를_분리하고_결과를_정렬합니다() -> None:
    arm = next(item for item in MODEL_ARMS if item.name == "multilingual-e5-large")
    client, calls = _client([[1.0, 0.0], [0.0, 1.0], [0.9, 0.1]])
    documents = (
        CandidateDocument("a", "첫 문서", "test"),
        CandidateDocument("b", "둘째 문서", "test"),
    )
    cases = (RetrievalCase("q", "질의", "a", "test", "test"),)

    result = embed_and_rank(client, arm, cases, documents)

    assert calls[0]["input"] == ["passage: 첫 문서", "passage: 둘째 문서"]
    assert calls[1]["input"] == ["query: 질의"]
    assert result.rankings == (("a", "b"),)
    assert (result.dimensions, result.input_tokens) == (2, 6)
    assert len(result.input_sha256) == 64


def test_input_type모델은_role별_provider_contract를_보냅니다() -> None:
    arm = next(item for item in MODEL_ARMS if item.name == "voyage-4-large")
    client, calls = _client([[1.0], [1.0]])

    embed_and_rank(
        client,
        arm,
        (RetrievalCase("q", "질의", "a", "test", "test"),),
        (CandidateDocument("a", "문서", "test"),),
    )

    assert [call["input_type"] for call in calls] == ["document", "query"]


def test_provider가_vector를_누락하면_실패합니다() -> None:
    arm = MODEL_ARMS[0]
    client, _ = _client([])

    with pytest.raises(ValueError, match="다른 vector 수"):
        embed_and_rank(
            client,
            arm,
            (RetrievalCase("q", "질의", "a", "test", "test"),),
            (CandidateDocument("a", "문서", "test"),),
        )
