import hashlib
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from tests.evaluation.live_context.matching import ActualUnit
from tests.evaluation.live_context.public_smoke import (
    FIXTURE,
    PUBLIC_FIXTURE,
    PublicSmokeBatch,
    PublicSmokeEvaluation,
)
from tests.evaluation.live_context.quality import references_summary

__all__ = ["public_smoke_report"]

_DATASET_VERSION = 1


def public_smoke_report(
    batch: PublicSmokeBatch[Any],
    *,
    classifier_calls: Mapping[str, Mapping[str, Any]],
    judge_report: Mapping[str, Any] | None,
) -> dict[str, Any]:
    matcher_failures = (
        *batch.execution_failures,
        *(failure for evaluation in batch.evaluations for failure in evaluation.failures),
    )
    report_failures = _report_failures(batch, classifier_calls, judge_report)
    failures = (*batch.failures, *report_failures)
    return {
        "reportVersion": 1,
        "datasetVersion": _DATASET_VERSION,
        "datasetFiles": {
            FIXTURE.name: _file_hash(FIXTURE),
            PUBLIC_FIXTURE.name: _file_hash(PUBLIC_FIXTURE),
        },
        "requestedCaseIds": list(batch.requested_case_names),
        "completedCaseIds": [evaluation.case.name for evaluation in batch.evaluations],
        "matcherPassed": not matcher_failures,
        "evaluationPassed": not failures,
        "classifierCalls": {case_id: dict(report) for case_id, report in classifier_calls.items()},
        "cases": {
            evaluation.case.name: _evaluation(evaluation) for evaluation in batch.evaluations
        },
        "references": references_summary(
            tuple(unit for evaluation in batch.evaluations for unit in evaluation.emitted),
            sum(evaluation.result.trimmed_references for evaluation in batch.evaluations),
        ),
        "judge": None if judge_report is None else dict(judge_report),
        "failures": list(failures),
    }


def _evaluation(evaluation: PublicSmokeEvaluation) -> dict[str, Any]:
    result = evaluation.result
    return {
        "classifier": {
            "modelVersion": result.model_version,
            "promptVersion": result.prompt_version,
            "tokenizerVersion": result.tokenizer_version,
            "shortlistVersion": result.shortlist_version,
        },
        "counts": {
            "rawDeltas": result.raw_delta_count,
            "semanticUnits": result.semantic_unit_count,
            "emitted": len(evaluation.emitted),
            "expected": len(evaluation.case.expected_units),
            "matched": evaluation.report.matched_supported_units,
        },
        "saturation": {
            "rawDelta": result.raw_delta_saturated,
            "semanticUnit": result.semantic_unit_saturated,
        },
        "trimmedReferences": result.trimmed_references,
        "emittedUnits": [_actual(unit) for unit in evaluation.emitted],
        "failures": list(evaluation.failures),
    }


def _actual(unit: ActualUnit) -> dict[str, Any]:
    return {
        "operation": unit.operation,
        "kind": unit.kind,
        "targetOrdinal": unit.target_ordinal,
        "evidenceLines": sorted(unit.evidence_lines),
        "referenceLines": sorted(unit.reference_lines),
        "content": unit.content,
    }


def _file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _report_failures(
    batch: PublicSmokeBatch[Any],
    classifier_calls: Mapping[str, Mapping[str, Any]],
    judge_report: Mapping[str, Any] | None,
) -> tuple[str, ...]:
    completed = {evaluation.case.name for evaluation in batch.evaluations}
    requested = set(batch.requested_case_names)
    failures = [
        f"report: classifier call이 없습니다: {case_id}"
        for case_id in sorted(completed - classifier_calls.keys())
    ]
    failures.extend(
        f"report: 요청하지 않은 classifier call입니다: {case_id}"
        for case_id in sorted(classifier_calls.keys() - requested)
    )
    if batch.judged is not None and judge_report is None:
        failures.append("report: judge 결과가 없습니다")
    return tuple(failures)
