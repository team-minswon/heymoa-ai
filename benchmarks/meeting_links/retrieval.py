"""회의 간 연결의 후보 검색입니다. 모델을 부르기 전에 지난 항목 id 만 골라 둡니다.

1. 이번 명제 종류로 볼 지난 항목 종류를 좁힙니다(`_POOLS`). 충돌은 결정끼리, 완료는 할 일, 해결은 질문·이슈
2. 글자 trigram 유사도(pg_trgm 과 같은 낱말 패딩) · 임베딩 코사인 · 최근성 세 순위를 RRF 로 합칩니다
3. 상위 k 개 id 만 돌려줍니다. 본문은 그 id 의 것만 모델 입력에 실립니다

임베딩은 비용 0 을 지키려고 로컬 `multilingual-e5-small` 입니다. 운영은 `text-embedding-3-small` 이라 순위가
다를 수 있습니다 — 결론을 운영에 옮길 때 그 차이를 적습니다.
"""

import hashlib
import re
from collections.abc import Sequence
from functools import lru_cache
from typing import Any

import numpy as np

from benchmarks.meeting_links.cache import JsonCache
from benchmarks.meeting_links.inputs import Proposal
from benchmarks.meeting_links.propositions import PastItem

__all__ = ["rank_candidates_rrf"]

_POOLS = {
    "DECISION": {"DECISION", "ACTION_ITEM", "QUESTION", "ISSUE"},
    "ACTION_ITEM": {"ACTION_ITEM", "DECISION", "ISSUE"},
    "STATUS_REPORT": {"ACTION_ITEM", "ISSUE", "QUESTION", "DECISION"},
    "QUESTION": {"QUESTION", "ISSUE", "DECISION"},
    "ISSUE": {"ISSUE", "QUESTION", "ACTION_ITEM"},
}
_RRF_K = 60
"""검색 관례 값입니다(제품 실시간 검색과 같음)."""
_MODEL = "intfloat/multilingual-e5-small"
_MIN_TRGM = 0.05
_MIN_COSINE = 0.80
"""두 축 모두 이 아래면 후보에서 뺍니다. e5 는 무관한 문장도 코사인이 0.7 대라 문턱이 높습니다."""


def rank_candidates_rrf(
    proposal: Proposal, pool: Sequence[PastItem], k: int
) -> tuple[PastItem, ...]:
    kinds = _POOLS.get(proposal.kind)
    narrowed = [item for item in pool if kinds is None or item.kind in kinds]
    if not narrowed:
        return ()
    query = _trigrams(proposal.content)
    trgm = [_similarity(query, _trigrams(item.content)) for item in narrowed]
    vectors = _embed(tuple(f"passage: {item.content}" for item in narrowed))
    cosine = list(vectors @ _embed((f"query: {proposal.content}",))[0])
    kept = [i for i in range(len(narrowed)) if trgm[i] >= _MIN_TRGM or cosine[i] >= _MIN_COSINE]
    if not kept:
        return ()
    score = dict.fromkeys(kept, 0.0)
    for axis in (trgm, cosine, [(item.meeting_date, item.id) for item in narrowed]):
        for rank, i in enumerate(sorted(kept, key=lambda j: axis[j], reverse=True), start=1):
            score[i] += 1 / (_RRF_K + rank)
    best = sorted(kept, key=lambda i: score[i], reverse=True)[:k]
    return tuple(narrowed[i] for i in best)


def _trigrams(text: str) -> frozenset[str]:
    """pg_trgm 처럼 낱말마다 앞 두 칸·뒤 한 칸을 띄워 3글자 조각을 냅니다."""
    grams: set[str] = set()
    for word in re.findall(r"\w+", text.lower()):
        padded = f"  {word} "
        grams.update(padded[i : i + 3] for i in range(len(padded) - 2))
    return frozenset(grams)


def _similarity(left: frozenset[str], right: frozenset[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def _embed(texts: tuple[str, ...]) -> np.ndarray:
    cache = _cache()
    keys = [hashlib.sha256(t.encode()).hexdigest()[:24] for t in texts]
    missing = [t for t, key in zip(texts, keys, strict=True) if cache.get(key) is None]
    if missing:
        for text, vector in zip(
            missing,
            _model().encode(list(missing), normalize_embeddings=True, batch_size=64),
            strict=True,
        ):
            cache.put(
                hashlib.sha256(text.encode()).hexdigest()[:24], [round(float(x), 5) for x in vector]
            )
    return np.array([cache.get(key) for key in keys], dtype=np.float32)


@lru_cache(maxsize=1)
def _cache() -> JsonCache:
    return JsonCache("embeddings-e5-small")


@lru_cache(maxsize=1)
def _model() -> Any:
    import torch
    from sentence_transformers import SentenceTransformer

    return SentenceTransformer(_MODEL, device="cuda" if torch.cuda.is_available() else "cpu")
