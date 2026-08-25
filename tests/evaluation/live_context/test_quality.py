import json
import os
from collections.abc import Callable
from dataclasses import asdict

import pytest

from tests.evaluation.conftest import RunLiveContext
from tests.evaluation.live_context.cases import AnnotatedCaseSet, Split
from tests.evaluation.live_context.quality import (
    CaseEvaluation,
    QualityReport,
    V2EntryReport,
    actual_units,
    evaluate_quality,
    require_quality,
)

EVAL_SPLIT_ENV = "APP452_PRIVATE_EVAL_SPLIT"


@pytest.mark.asyncio
async def test_pinned_live_context_semantic_quality(
    live_context_case_set: AnnotatedCaseSet,
    run_live_context: RunLiveContext,
    record_property: Callable[[str, object], None],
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

    report = evaluate_quality(
        tuple(evaluations),
        live_context_case_set.protocol,
        corpus_cases=live_context_case_set.cases,
    )
    payload = _v2_entry_payload(report.v2_entry)
    record_property("app452_v2_entry", payload)
    print(f"APP452_V2_ENTRY={payload}")
    quality = _quality_payload(report)
    record_property("app452_quality", quality)
    print(f"APP452_QUALITY={quality}")
    require_quality(report)


def _requested_split() -> Split:
    raw = os.environ.get(EVAL_SPLIT_ENV)
    if raw not in {item.value for item in Split}:
        pytest.fail(f"{EVAL_SPLIT_ENV}는 TRAIN, DEV 또는 TEST로 명시해야 합니다")
    return Split(raw)


def _v2_entry_payload(report: V2EntryReport) -> str:
    return json.dumps(asdict(report), ensure_ascii=False, sort_keys=True)


def _quality_payload(report: QualityReport) -> str:
    """kind·회의 유형·phenomenon 단면을 표본 수까지 남깁니다. 점수와 개수뿐입니다."""
    return json.dumps(asdict(report), ensure_ascii=False, sort_keys=True)
