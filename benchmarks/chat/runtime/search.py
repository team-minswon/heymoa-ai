"""전사 검색 대역입니다. 케이스의 회의록 전사에서 질의 어휘로 찾아 돌려줍니다.

**실제 pgvector 가 아닙니다.** 그래도 질의에 반응해야 합니다. 질의와 무관한 고정 결과를 주면 모델이
「검색을 고르는가」만 재고 「찾는가」를 못 잽니다(APP-764). 점수는 질의 낱말의 2·3글자 조각이 줄에 몇 개
들었는가이고, 긴 조각일수록 무겁게 셉니다.
"""

import string
from collections.abc import Sequence
from typing import Any, Self

from benchmarks.chat.cases import EVAL_NOTE_ID, ChatCase
from heymoa.application.interfaces.transcript_search import (
    RetrievedHitDto,
    TranscriptIndexWriter,
    TranscriptReader,
)
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.value_objects.search import NoteScopeVo, SearchHitVo

__all__ = ["SEARCH_DOUBLE", "FakeSearch", "case_passages"]

SEARCH_DOUBLE = "lexical-ngram-v1"
"""manifest 에 남기는 검색 대역의 방식입니다. 찾는 법을 바꾸면 이름도 바꿉니다. manifest 에 이 칸이 비었으면
질의와 무관하게 케이스의 고정 결과를 주던 옛 대역으로 돈 결과입니다."""

_GRAM_SIZES = (2, 3)
"""한글은 낱말에 조사가 붙어, 낱말 전체 대신 2·3글자 조각으로 겹침을 봅니다."""

_EDGE = string.punctuation + "“”‘’「」『』·…"


class FakeSearch(TranscriptIndexWriter, TranscriptReader):
    """케이스 전사 줄과 케이스가 심은 검색 결과에서 질의와 겹치는 줄을 점수순으로 돌려줍니다."""

    def __init__(self, passages: Sequence[SearchHitVo], *, min_term_chars: int) -> None:
        """
        Args:
            passages: 찾을 대상입니다. 같은 회의록의 같은 문장은 한 번만 둡니다.
            min_term_chars: 질의 낱말의 최소 길이입니다. 이보다 짧은 낱말은 조사처럼 아무 줄에나 들어 있어
                점수에서 뺍니다.
        """
        self._passages = list(dict.fromkeys(passages))
        self._min_term_chars = min_term_chars

    @classmethod
    def from_case(cls, case: ChatCase, *, min_term_chars: int, line_interval_ms: int) -> Self:
        """케이스 전사와 심은 검색 결과로 만듭니다(`case_passages`)."""
        return cls(case_passages(case, line_interval_ms), min_term_chars=min_term_chars)

    async def exists_covering_batches(self, note_id: str, segment_ids: Sequence[str]) -> bool:
        return False

    async def replace_all(self, note_id: str, chunks: Sequence[Any]) -> None:
        """평가는 색인을 안 합니다. 케이스 전사를 들고 시작합니다."""

    async def find_indexed_notes(self, note_ids: Sequence[str]) -> frozenset[str]:
        """케이스가 줄이나 검색 결과를 심은 회의는 색인된 것으로 봅니다."""
        return frozenset(hit.note_id for hit in self._passages if hit.note_id in note_ids)

    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[RetrievedHitDto]:
        grams = _query_grams(query, self._min_term_chars)
        ids = set(scope.note_ids)
        scored = [
            (score, at, hit)
            for at, hit in enumerate(self._passages)
            if hit.note_id in ids and (score := _score(grams, hit.text)) > 0
        ]
        scored.sort(key=lambda each: (-each[0], each[1]))
        # 실물 lane 이 내는 모양으로 감쌉니다. 도구의 RRF 가 `channels` 를 읽습니다.
        return [
            RetrievedHitDto(hit, frozenset({RetrievalChannel.VECTOR})) for *_, hit in scored[:limit]
        ]


def case_passages(case: ChatCase, line_interval_ms: int) -> list[SearchHitVo]:
    """케이스가 검색에 내놓는 말 전부입니다. 회의록 전사 줄과 케이스가 심은 검색 결과입니다.

    대역과 실물 색인이 같은 것을 찾게 하려고 둘이 이 함수 하나로 읽습니다.

    Args:
        line_interval_ms: 전사 줄의 시각 간격입니다. 노트 컨텍스트 대역과 같은 값이어야 검색 결과의 시각이
            `notes.read` 의 시각과 맞습니다.
    """
    bodies = dict(case.note_bodies)
    if case.profile == "note" and case.note and EVAL_NOTE_ID not in bodies:
        bodies[EVAL_NOTE_ID] = case.note
    lines = [
        SearchHitVo(note_id, str(line), at * line_interval_ms)
        for note_id, body in bodies.items()
        for at, line in enumerate(body.get("transcript", []))
    ]
    return [*lines, *(_to_hit(each) for each in case.search_hits)]


def _to_hit(raw: dict[str, Any]) -> SearchHitVo:
    return SearchHitVo(
        note_id=str(raw["noteId"]), text=str(raw["text"]), start_ms=int(raw["startMs"])
    )


def _query_grams(query: str, min_term_chars: int) -> frozenset[str]:
    terms = (word.strip(_EDGE).lower() for word in query.split())
    return frozenset(
        term[start : start + size]
        for term in terms
        if len(term) >= min_term_chars
        for size in _GRAM_SIZES
        for start in range(len(term) - size + 1)
    )


def _score(grams: frozenset[str], text: str) -> int:
    lowered = text.lower()
    return sum(len(gram) for gram in grams if gram in lowered)
