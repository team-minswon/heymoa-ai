"""RDS 후보 lexical lane의 순수 계산 reference ranker입니다."""

import math
import re
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from unicodedata import normalize

from benchmarks.retrieval.corpus import CandidateDocument

__all__ = ["lexical_rankings", "reciprocal_rank_fusion"]

type Ranking = tuple[str, ...]
type Scorer = Callable[[str, str], float]


def lexical_rankings(query: str, documents: Sequence[CandidateDocument]) -> dict[str, Ranking]:
    """동일 candidate pool을 bigram, trigram과 BM25로 각각 정렬합니다."""
    return {
        "bigm-reference": _rank(query, documents, lambda q, d: _ngram_similarity(q, d, 2)),
        "trgm-reference": _rank(query, documents, lambda q, d: _ngram_similarity(q, d, 3)),
        "bm25-reference": _bm25_rank(query, documents),
    }


def reciprocal_rank_fusion(rankings: Sequence[Ranking], *, constant: int = 60) -> Ranking:
    if not rankings:
        raise ValueError("RRF에는 ranking이 하나 이상 필요합니다")
    scores: dict[str, float] = defaultdict(float)
    for ranking in rankings:
        if len(set(ranking)) != len(ranking):
            raise ValueError("RRF 입력 ranking에 candidate가 중복되었습니다")
        for rank, candidate_id in enumerate(ranking, start=1):
            scores[candidate_id] += 1 / (constant + rank)
    return tuple(sorted(scores, key=lambda item: (-scores[item], item)))


def _rank(query: str, documents: Sequence[CandidateDocument], scorer: Scorer) -> Ranking:
    scored = ((item.candidate_id, scorer(query, item.text)) for item in documents)
    return tuple(
        candidate_id for candidate_id, _ in sorted(scored, key=lambda row: (-row[1], row[0]))
    )


def _ngram_similarity(left: str, right: str, size: int) -> float:
    left_grams = _ngrams(left, size)
    right_grams = _ngrams(right, size)
    if not left_grams or not right_grams:
        return 0.0
    overlap = len(left_grams & right_grams)
    return overlap / max(len(left_grams), len(right_grams))


def _ngrams(value: str, size: int) -> set[str]:
    compact = f" {_normalized(value)} "
    return {compact[index : index + size] for index in range(len(compact) - size + 1)}


def _bm25_rank(query: str, documents: Sequence[CandidateDocument]) -> Ranking:
    tokenized = [_tokens(item.text) for item in documents]
    query_tokens = set(_tokens(query))
    average_length = sum(map(len, tokenized)) / len(tokenized)
    frequencies = Counter(token for tokens in tokenized for token in set(tokens))
    scored = []
    for item, tokens in zip(documents, tokenized, strict=True):
        counts = Counter(tokens)
        score = sum(
            _bm25_term(
                counts[token], frequencies[token], len(tokens), average_length, len(documents)
            )
            for token in query_tokens
        )
        scored.append((item.candidate_id, score))
    return tuple(
        candidate_id for candidate_id, _ in sorted(scored, key=lambda row: (-row[1], row[0]))
    )


def _bm25_term(tf: int, document_frequency: int, length: int, average: float, total: int) -> float:
    if not tf:
        return 0.0
    k1 = 1.2
    b = 0.75
    inverse = math.log(1 + (total - document_frequency + 0.5) / (document_frequency + 0.5))
    return inverse * tf * (k1 + 1) / (tf + k1 * (1 - b + b * length / average))


def _tokens(value: str) -> tuple[str, ...]:
    return tuple(re.findall(r"[0-9a-z가-힣]+", _normalized(value)))


def _normalized(value: str) -> str:
    return normalize("NFKC", value).casefold()
