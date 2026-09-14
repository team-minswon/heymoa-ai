"""축마다 세운 순위를 RRF 로 합칩니다. 순위만 쓰므로 스케일이 다른 축을 섞을 수 있습니다."""

from collections.abc import Hashable, Mapping, Sequence

__all__ = ["fused_score", "ranks_of"]

_RRF_K = 60
"""RRF 상수입니다. 관례값이고, 순위만 쓰므로 축의 스케일이 달라도 됩니다."""


def ranks_of[K: Hashable](scores: Mapping[K, float], order: Mapping[K, int]) -> dict[K, int]:
    """높은 점수가 1위입니다. 동점은 `order` 로 풉니다. `scores` 에 없는 키는 그 축에 서지 않습니다."""
    ordered = sorted(scores, key=lambda key: (-scores[key], order[key]))
    return {key: place for place, key in enumerate(ordered, start=1)}


def fused_score[K: Hashable](ranks: Sequence[Mapping[K, int]], key: K) -> float:
    """축마다 `1/(_RRF_K + 순위)` 를 더합니다. 그 축이 세우지 않은 키는 그 축에서 점수를 못 받습니다."""
    return sum(1.0 / (_RRF_K + rank[key]) for rank in ranks if key in rank)
