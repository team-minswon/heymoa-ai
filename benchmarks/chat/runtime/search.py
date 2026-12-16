"""전사 검색 대역입니다. 케이스의 회의록 전사에서 질의 어휘로 찾아 돌려줍니다.

**실제 pgvector 가 아닙니다.** 그래도 질의에 반응해야 합니다. 질의와 무관한 고정 결과를 주면 모델이
「검색을 고르는가」만 재고 「찾는가」를 못 잽니다(APP-764). 점수는 질의 낱말이 줄에 얼마나 들었는가이고, 긴
낱말일수록 무겁게 셉니다. 낱말을 대는 법은 언어마다 다릅니다. 한국어는 조사가 붙어 2·3글자 조각으로, 영어는
조각이 남의 낱말(`plan` 과 `planet`)에 맞아 낱말 단위로 댑니다.
"""

import re
import string
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Self

from benchmarks.chat.cases import EVAL_NOTE_ID, ChatCase
from heymoa.application.interfaces.search.transcript_search import (
    RetrievedHitDto,
    TranscriptIndexWriter,
    TranscriptReader,
)
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.search import NoteScopeVo, SearchHitVo

__all__ = ["SEARCH_DOUBLES", "FakeSearch", "case_passages"]

_GRAM_SIZES = (2, 3)
"""한글은 낱말에 조사가 붙어, 낱말 전체 대신 2·3글자 조각으로 겹침을 봅니다."""

_EDGE = string.punctuation + "“”‘’「」『』·…"

_WORD = re.compile(r"[a-z0-9]+")
_SUFFIXES = (("ies", "y"), ("ing", ""), ("ed", ""), ("es", ""), ("s", ""))
_STEM_MIN = 3
"""어간을 떼고 남아야 하는 글자 수입니다. `bus`·`red` 가 `bu`·`r` 이 되지 않게 합니다."""

_STOPWORDS = frozenset(
    "the a an and or but of to in on at for from with by about as is are was were be been "
    "do does did what which who whom when where why how this that these those it its "
    "we you they he she i me my our your their there any some all can could would will "
    "should please tell show find me us".split()
)
"""어느 줄에나 드는 기능어입니다. 세면 핵심어 없는 검색도 줄을 돌려받습니다."""


class FakeSearch(TranscriptIndexWriter, TranscriptReader):
    """케이스 전사 줄과 케이스가 심은 검색 결과에서 질의와 겹치는 줄을 점수순으로 돌려줍니다."""

    def __init__(
        self,
        passages: Sequence[SearchHitVo],
        *,
        min_term_chars: int,
        language: Language = Language.KO,
    ) -> None:
        """
        Args:
            passages: 찾을 대상입니다. 같은 회의록의 같은 문장은 한 번만 둡니다.
            min_term_chars: 질의 낱말의 최소 길이입니다. 이보다 짧은 낱말은 조사처럼 아무 줄에나 들어 있어
                점수에서 뺍니다.
            language: 낱말을 대는 법을 고릅니다. 찾는 대상의 언어입니다.
        """
        self._passages = list(dict.fromkeys(passages))
        self._min_term_chars = min_term_chars
        self._lexicon = _LEXICONS[language]

    @classmethod
    def from_case(
        cls,
        case: ChatCase,
        *,
        min_term_chars: int,
        line_interval_ms: int,
        language: Language = Language.KO,
    ) -> Self:
        """케이스 전사와 심은 검색 결과로 만듭니다(`case_passages`)."""
        return cls(
            case_passages(case, line_interval_ms), min_term_chars=min_term_chars, language=language
        )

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
        terms = self._lexicon.terms(query, self._min_term_chars)
        ids = set(scope.note_ids)
        scored = [
            (score, at, hit)
            for at, hit in enumerate(self._passages)
            if hit.note_id in ids and (score := self._lexicon.score(terms, hit.text)) > 0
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


def _stem(word: str) -> str:
    for suffix, replacement in _SUFFIXES:
        if word.endswith(suffix) and len(word) - len(suffix) >= _STEM_MIN:
            return word[: -len(suffix)] + replacement
    return word


def _stems(text: str) -> frozenset[str]:
    return frozenset(_stem(word) for word in _WORD.findall(text.lower()))


def _query_words(query: str, min_term_chars: int) -> frozenset[str]:
    return frozenset(
        _stem(word)
        for word in _WORD.findall(query.lower())
        if len(word) >= min_term_chars and word not in _STOPWORDS
    )


def _word_score(terms: frozenset[str], text: str) -> int:
    return sum(len(term) for term in terms & _stems(text))


@dataclass(frozen=True, slots=True)
class _Lexicon:
    name: str
    """manifest 에 남기는 이름입니다. 찾는 법을 바꾸면 이름도 바꿉니다."""

    terms: Callable[[str, int], frozenset[str]]
    score: Callable[[frozenset[str], str], int]


_LEXICONS = {
    Language.KO: _Lexicon("lexical-ngram-v1", _query_grams, _score),
    Language.EN: _Lexicon("lexical-word-v1", _query_words, _word_score),
}

SEARCH_DOUBLES: Mapping[Language, str] = {
    language: lexicon.name for language, lexicon in _LEXICONS.items()
}
"""manifest `search_double` 에 남기는 언어별 대역 이름입니다. manifest 에 이 칸이 비었으면 질의와 무관하게
케이스의 고정 결과를 주던 옛 대역으로 돈 결과입니다."""
