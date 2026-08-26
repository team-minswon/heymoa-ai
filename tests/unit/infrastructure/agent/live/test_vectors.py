"""후보 벡터 캐시 — 조용히 새는 두 자리.

**둘 다 실패가 안 보입니다.** 새면 cycle 은 계속 돌고 의미 축만 조금씩 비어 갑니다.
그래서 지표로도 안 잡히고, 오래 돌아야 드러납니다.
"""

from typing import Any

from heymoa.application.dto.live_context import CandidateHead
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.live_context import CandidateKind, CandidateStatus
from heymoa.infrastructure.agent.live.inputs.vectors import VectorCache

QUERY = "질의"


def _head(ordinal: int, content: str) -> CandidateHead:
    return CandidateHead(
        candidate_id=parse_tsid("0K9GVJT2C4Q2B"),
        ordinal=ordinal,
        revision=1,
        kind=CandidateKind.DECISION,
        status=CandidateStatus.OPEN,
        close_reason=None,
        content=content,
        created_sequence=1,
        last_evidence_sequence=1,
        ai_semantic_revision_count=0,
    )


class _Source:
    """문서 임베딩이 요청보다 짧게 오는 경우를 재현합니다."""

    def __init__(self, *, returns: int | None = None) -> None:
        self._returns = returns
        self.asked: list[list[str]] = []

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        self.asked.append(list(texts))
        count = len(texts) if self._returns is None else self._returns
        return [[float(i)] for i in range(count)]

    async def aembed_query(self, text: str) -> list[float]:
        return [0.0]


async def _build(cache: VectorCache, *contents: str) -> Any:
    built = await cache.build(QUERY, [_head(i, c) for i, c in enumerate(contents, start=1)])
    await cache.drain()
    return built


async def test_짧게_온_응답은_다음_cycle이_다시_던진다() -> None:
    """못 받은 해시가 `_inflight` 에 남으면 그 후보는 영영 임베딩되지 않습니다."""
    source = _Source(returns=1)
    cache = VectorCache(source)

    await _build(cache, "가", "나")
    await _build(cache, "가", "나")

    assert source.asked[1] == ["나"]


async def test_받은_만큼은_담는다() -> None:
    source = _Source(returns=1)
    cache = VectorCache(source)
    await _build(cache, "가", "나")

    built = await _build(cache, "가")

    assert built is not None and built.candidates == {1: (0.0,)}


async def test_상한을_넘으면_오래_넣은_것부터_버린다() -> None:
    """상한이 없으면 지나간 회의의 벡터가 남아 메모리가 회의 수에 비례해 늡니다."""
    cache = VectorCache(_Source(), max_entries=2)
    await _build(cache, "가", "나")
    await _build(cache, "다")

    built = await _build(cache, "가")

    assert built is not None and built.candidates == {}


async def test_상한_안에_있는_것은_다시_안_묻는다() -> None:
    source = _Source()
    cache = VectorCache(source, max_entries=2)
    await _build(cache, "가")

    await _build(cache, "가")

    assert source.asked == [["가"]]


async def test_같은_말을_하는_후보를_두_번_임베딩하지_않는다() -> None:
    """cold cache 에서는 `_inflight` 가 아직 비어 있어 같은 해시가 목록에 여러 번 듭니다."""
    source = _Source()
    cache = VectorCache(source)

    await _build(cache, "같은 말", "같은 말", "같은 말")

    assert source.asked == [["같은 말"]]
