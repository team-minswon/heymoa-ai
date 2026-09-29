"""명제 후보 집합에서 gold target 회수 품질을 계산합니다."""

import math
from dataclasses import dataclass

__all__ = ["RetrievalObservation", "RetrievalQuality", "measure_retrieval"]

_CUTOFFS = (1, 3, 6, 12)


@dataclass(frozen=True)
class RetrievalObservation:
    """한 의미 단위의 후보 집합, 검색 순위와 최종 target 선택입니다."""

    case_id: str
    candidate_pool_size: int
    relevant_ids: frozenset[str]
    ranked_ids: tuple[str, ...]
    selected_target_ids: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        if not self.case_id:
            raise ValueError("case_id는 비어 있을 수 없습니다")
        if self.candidate_pool_size < len(self.ranked_ids):
            raise ValueError("candidate_pool_size가 검색 순위보다 작습니다")
        if len(set(self.ranked_ids)) != len(self.ranked_ids):
            raise ValueError("검색 순위에 같은 candidate가 두 번 있습니다")
        if len(set(self.selected_target_ids)) != len(self.selected_target_ids):
            raise ValueError("선택한 target에 중복이 있습니다")
        if not set(self.selected_target_ids) <= set(self.ranked_ids):
            raise ValueError("shortlist 밖 candidate를 target으로 선택했습니다")


@dataclass(frozen=True)
class RetrievalQuality:
    """Target-bearing case와 no-target case를 섞지 않은 검색 지표입니다."""

    cases: int
    target_cases: int
    no_target_cases: int
    candidate_pool_min: int
    candidate_pool_max: int
    recall_at: tuple[tuple[int, float], ...]
    reciprocal_rank: float
    ndcg_at: tuple[tuple[int, float], ...]
    no_target_precision: float
    no_target_recall: float
    forced_target_cases: int


def measure_retrieval(observations: tuple[RetrievalObservation, ...]) -> RetrievalQuality:
    """고정 cutoff에서 macro recall, MRR, nDCG와 no-target 판정을 계산합니다."""
    if not observations:
        raise ValueError("retrieval observation이 하나 이상 필요합니다")
    case_ids = tuple(item.case_id for item in observations)
    if len(set(case_ids)) != len(case_ids):
        raise ValueError("case_id가 중복되었습니다")

    targeted = tuple(item for item in observations if item.relevant_ids)
    no_target = tuple(item for item in observations if not item.relevant_ids)
    predicted_no_target = tuple(item for item in observations if not item.selected_target_ids)
    true_no_target = sum(not item.relevant_ids for item in predicted_no_target)
    correct_abstentions = sum(not item.selected_target_ids for item in no_target)

    return RetrievalQuality(
        cases=len(observations),
        target_cases=len(targeted),
        no_target_cases=len(no_target),
        candidate_pool_min=min(item.candidate_pool_size for item in observations),
        candidate_pool_max=max(item.candidate_pool_size for item in observations),
        recall_at=tuple((cutoff, _macro_recall(targeted, cutoff)) for cutoff in _CUTOFFS),
        reciprocal_rank=_mean(tuple(_reciprocal_rank(item) for item in targeted)),
        ndcg_at=tuple(
            (cutoff, _mean(tuple(_ndcg(item, cutoff) for item in targeted))) for cutoff in _CUTOFFS
        ),
        no_target_precision=true_no_target / len(predicted_no_target)
        if predicted_no_target
        else 0.0,
        no_target_recall=correct_abstentions / len(no_target) if no_target else 0.0,
        forced_target_cases=sum(bool(item.selected_target_ids) for item in no_target),
    )


def _macro_recall(observations: tuple[RetrievalObservation, ...], cutoff: int) -> float:
    return _mean(
        tuple(
            len(item.relevant_ids & set(item.ranked_ids[:cutoff])) / len(item.relevant_ids)
            for item in observations
        )
    )


def _reciprocal_rank(item: RetrievalObservation) -> float:
    rank = next(
        (
            index
            for index, candidate in enumerate(item.ranked_ids, start=1)
            if candidate in item.relevant_ids
        ),
        None,
    )
    return 1.0 / rank if rank is not None else 0.0


def _ndcg(item: RetrievalObservation, cutoff: int) -> float:
    gains = sum(
        1.0 / math.log2(rank + 1)
        for rank, candidate in enumerate(item.ranked_ids[:cutoff], start=1)
        if candidate in item.relevant_ids
    )
    ideal = sum(
        1.0 / math.log2(rank + 1) for rank in range(1, min(len(item.relevant_ids), cutoff) + 1)
    )
    return gains / ideal


def _mean(values: tuple[float, ...]) -> float:
    return sum(values) / len(values) if values else 0.0
