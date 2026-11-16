"""축마다 세운 순위를 RRF 로 합칩니다. 순위만 쓰므로 스케일이 다른 축을 섞을 수 있습니다."""

from collections.abc import Hashable, Mapping, Sequence

__all__ = ["fuse_axes", "fuse_lists", "fused_score", "ranks_of"]

_RRF_K = 60
"""RRF 상수의 관례값입니다. 정책(`retrieval.rrf_k` · `classification.rrf_k`)의 기본값과 같은 값입니다."""


def ranks_of[K: Hashable](scores: Mapping[K, float], order: Mapping[K, int]) -> dict[K, int]:
    """높은 점수가 1위입니다. 동점은 `order` 로 풉니다. `scores` 에 없는 키는 그 축에 서지 않습니다."""
    ordered = sorted(scores, key=lambda key: (-scores[key], order[key]))
    return {key: place for place, key in enumerate(ordered, start=1)}


def fused_score[K: Hashable](
    ranks: Sequence[Mapping[K, int]],
    key: K,
    *,
    k: int = _RRF_K,
    weights: Sequence[float] | None = None,
) -> float:
    """축마다 `가중치/(k + 순위)` 를 더합니다. 그 축이 세우지 않은 키는 그 축에서 점수를 못 받습니다.

    가중치를 안 주면 축마다 1 입니다(표준 RRF).
    """
    scale = weights if weights is not None else [1.0] * len(ranks)
    return sum(w / (k + rank[key]) for rank, w in zip(ranks, scale, strict=True) if key in rank)


def fuse_lists[K: Hashable](rankings: Sequence[Sequence[K]], *, k: int = _RRF_K) -> list[K]:
    """순위 목록 여럿을 RRF 로 합친 한 목록입니다. 동점은 먼저 나온 것이 앞입니다.

    질의 여럿으로 같은 것을 찾을 때 씁니다. 여러 질의에 함께 걸린 것이 위로 올라옵니다.
    """
    order: dict[K, int] = {}
    for ranking in rankings:
        for key in ranking:
            order.setdefault(key, len(order))
    ranks = [{key: place for place, key in enumerate(ranking, start=1)} for ranking in rankings]
    scores = {key: fused_score(ranks, key, k=k) for key in order}
    return sorted(order, key=lambda key: (-scores[key], order[key]))


def fuse_axes[K: Hashable](axes: Sequence[Mapping[K, float]], order: Mapping[K, int]) -> list[K]:
    """`order` 의 키를 축마다 점수로 줄 세우고 RRF 로 합친 순서입니다. 동점은 `order` 로 풉니다.

    빈 축은 순위에 끼지 않습니다. 축에 없는 키는 그 축에서 점수를 못 받습니다.
    """
    ranks = [ranks_of(axis, order) for axis in axes if axis]
    return sorted(order, key=lambda key: (-fused_score(ranks, key), order[key]))
