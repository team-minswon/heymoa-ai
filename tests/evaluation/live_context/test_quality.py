import os

import pytest

from tests.evaluation.conftest import RunLiveContext
from tests.evaluation.live_context.cases import AnnotatedCaseSet, Split
from tests.evaluation.live_context.quality import (
    CaseEvaluation,
    actual_units,
    evaluate_quality,
    require_quality,
)

EVAL_SPLIT_ENV = "APP452_PRIVATE_EVAL_SPLIT"


@pytest.mark.asyncio
async def test_pinned_live_context_semantic_quality(
    live_context_case_set: AnnotatedCaseSet,
    run_live_context: RunLiveContext,
) -> None:
    split = _requested_split()
    selected = tuple(case for case in live_context_case_set.cases if case.identity.split is split)
    if not selected:
        pytest.fail(f"private artifact에 {split.value} case가 없습니다")

    evaluations: list[CaseEvaluation] = []
    for case in selected:
        result = await run_live_context(case)
        evaluations.append(
            CaseEvaluation(
                case,
                actual_units(result, case.snapshot.candidates),
                result.raw_delta_saturated,
                result.semantic_unit_saturated,
            )
        )

    require_quality(evaluate_quality(tuple(evaluations), live_context_case_set.protocol))


def _requested_split() -> Split:
    raw = os.environ.get(EVAL_SPLIT_ENV)
    if raw not in {item.value for item in Split}:
        pytest.fail(f"{EVAL_SPLIT_ENV}는 TRAIN, DEV 또는 TEST로 명시해야 합니다")
    return Split(raw)
