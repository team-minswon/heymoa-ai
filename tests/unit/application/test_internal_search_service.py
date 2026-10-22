"""외부 에이전트 검색 유스케이스. 받은 범위 그대로 찾고, 결과 수는 정책 안에서만 받습니다."""

import math
from typing import Any

import pytest

from heymoa.application.dto.project_analysis.input import ApprovedReferenceDto
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.project_knowledge_index import KnowledgeScoreDto
from heymoa.application.interfaces.transcript_search import RetrievedHitDto
from heymoa.application.policies.retrieval import InternalSearchPolicy, RetrievalChannel
from heymoa.application.services.internal_search_service import (
    InternalSearchService,
    KnowledgeHitDto,
)
from heymoa.domain.exceptions import SearchLimitError
from heymoa.domain.value_objects.search import NoteScopeVo, SearchHitVo

POLICY = InternalSearchPolicy(default_limit=10, max_limit=30)
PROJECT_A = parse_tsid("0K9GVJT2C4P0A")
PROJECT_B = parse_tsid("0K9GVJT2C4P0B")


class _Transcripts:
    def __init__(self) -> None:
        self.asked: list[tuple[NoteScopeVo, str, int]] = []

    async def find_similar(self, scope: NoteScopeVo, query: str, limit: int) -> list[Any]:
        self.asked.append((scope, query, limit))
        hit = SearchHitVo("0NOTE00000001", "결제 재시도는 세 번", 1200)
        return [RetrievedHitDto(hit, frozenset({RetrievalChannel.VECTOR}))]

    async def find_indexed_notes(self, note_ids: Any) -> frozenset[str]:
        return frozenset()


class _Knowledge:
    def __init__(self, scores: dict[Any, tuple[KnowledgeScoreDto, ...]]) -> None:
        self._scores = scores

    async def find_scores(
        self, project_id: Any, queries: tuple[str, ...]
    ) -> tuple[tuple[KnowledgeScoreDto, ...], ...]:
        return (self._scores.get(project_id, ()),)


def _service(transcripts: Any = None, knowledge: Any = None) -> InternalSearchService:
    unused: Any = None
    reader: Any = transcripts or _Transcripts()
    index: Any = knowledge or _Knowledge({})
    return InternalSearchService(reader, unused, unused, index, POLICY)


def _score(item: str, surface: float, semantic: float | None) -> KnowledgeScoreDto:
    return KnowledgeScoreDto(ApprovedReferenceDto(parse_tsid(item), 1), surface, semantic)


async def test_전사는_받은_노트_범위_그대로_찾는다() -> None:
    transcripts = _Transcripts()

    await _service(transcripts).search_transcripts("결제", ("0NOTE00000001",), 5)

    assert transcripts.asked == [(NoteScopeVo(("0NOTE00000001",)), "결제", 5)]


async def test_limit_을_생략하면_정책_기본값으로_찾는다() -> None:
    transcripts = _Transcripts()

    await _service(transcripts).search_transcripts("결제", ("0NOTE00000001",), None)

    assert transcripts.asked[0][2] == POLICY.default_limit


async def test_limit_이_상한을_넘으면_줄이지_않고_거절한다() -> None:
    with pytest.raises(SearchLimitError):
        await _service().search_transcripts("결제", ("0NOTE00000001",), POLICY.max_limit + 1)


async def test_지식은_프로젝트를_넘어_두_축_순위를_합친다() -> None:
    knowledge = _Knowledge(
        {
            PROJECT_A: (_score("0K9GVJT2C4K0A", 0.1, 0.2),),
            PROJECT_B: (_score("0K9GVJT2C4K0B", 0.9, 0.8),),
        }
    )

    found = await _service(knowledge=knowledge).search_knowledge(
        "결제", (PROJECT_A, PROJECT_B), None
    )

    assert [hit.project_id for hit in found] == [PROJECT_B, PROJECT_A]


async def test_의미_축이_NaN_인_지식은_표면형_축으로만_선다() -> None:
    knowledge = _Knowledge(
        {
            PROJECT_A: (
                _score("0K9GVJT2C4K0A", 0.9, math.nan),
                _score("0K9GVJT2C4K0C", 0.5, 0.9),
            )
        }
    )

    found = await _service(knowledge=knowledge).search_knowledge("결제", (PROJECT_A,), None)

    assert found[0] == KnowledgeHitDto(
        PROJECT_A, ApprovedReferenceDto(parse_tsid("0K9GVJT2C4K0C"), 1)
    )


async def test_항목_id_가_같아도_프로젝트가_다르면_따로_싣는다() -> None:
    """승인 지식 색인의 키는 프로젝트와 항목의 쌍입니다. 항목만으로 묶으면 한 프로젝트의 결과가 사라집니다."""
    same = _score("0K9GVJT2C4K0A", 0.5, 0.5)
    knowledge = _Knowledge({PROJECT_A: (same,), PROJECT_B: (same,)})

    found = await _service(knowledge=knowledge).search_knowledge(
        "결제", (PROJECT_A, PROJECT_B), None
    )

    assert {hit.project_id for hit in found} == {PROJECT_A, PROJECT_B}
