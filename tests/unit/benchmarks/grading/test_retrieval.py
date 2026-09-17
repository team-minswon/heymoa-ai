import math

import pytest

from benchmarks.grading.retrieval import (
    RetrievalObservation,
    measure_retrieval,
)


def _ranked(count: int) -> tuple[str, ...]:
    return tuple(f"candidate-{index:03d}" for index in range(1, count + 1))


def test_수백_명제에서_target_순위_품질을_계산합니다() -> None:
    ranked = _ranked(500)
    quality = measure_retrieval(
        (
            RetrievalObservation("top-1", 500, frozenset({ranked[0]}), ranked[:12], (ranked[0],)),
            RetrievalObservation("top-6", 500, frozenset({ranked[5]}), ranked[:12], (ranked[5],)),
            RetrievalObservation("miss", 500, frozenset({ranked[99]}), ranked[:12]),
        )
    )

    assert quality.candidate_pool_min == quality.candidate_pool_max == 500
    assert dict(quality.recall_at) == {1: 1 / 3, 3: 1 / 3, 6: 2 / 3, 12: 2 / 3}
    assert math.isclose(quality.reciprocal_rank, (1 + 1 / 6) / 3)
    assert dict(quality.ndcg_at)[1] == pytest.approx(1 / 3)
    assert dict(quality.ndcg_at)[6] == pytest.approx((1 + 1 / math.log2(7)) / 3)


def test_여러_target은_하나만_맞혀도_전부_회수한_것으로_세지_않습니다() -> None:
    quality = measure_retrieval(
        (
            RetrievalObservation(
                "convergence",
                300,
                frozenset({"old-a", "old-b"}),
                ("old-a", "noise"),
                ("old-a",),
            ),
        )
    )

    assert dict(quality.recall_at)[12] == 0.5


def test_no_target은_강제_연결과_정상_보류를_분리합니다() -> None:
    quality = measure_retrieval(
        (
            RetrievalObservation("new-correct", 100, frozenset(), ("old-a",)),
            RetrievalObservation("new-forced", 100, frozenset(), ("old-a",), ("old-a",)),
            RetrievalObservation("target-missed", 100, frozenset({"old-a"}), ("old-b",)),
        )
    )

    assert quality.no_target_recall == 0.5
    assert quality.no_target_precision == 0.5
    assert quality.forced_target_cases == 1


@pytest.mark.parametrize(
    "observation, message",
    [
        (RetrievalObservation("small", 1, frozenset(), ()), "observation"),
    ],
)
def test_빈_관측은_거절합니다(observation: RetrievalObservation, message: str) -> None:
    del observation
    with pytest.raises(ValueError, match=message):
        measure_retrieval(())


def test_순위_중복과_shortlist_밖_target을_거절합니다() -> None:
    with pytest.raises(ValueError, match="같은 candidate"):
        RetrievalObservation("duplicate", 2, frozenset(), ("a", "a"))
    with pytest.raises(ValueError, match="shortlist 밖"):
        RetrievalObservation("outside", 2, frozenset(), ("a",), ("b",))
