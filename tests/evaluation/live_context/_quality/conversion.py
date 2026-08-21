from heymoa.application.dto.live_context import (
    AmendDelta,
    CandidateHead,
    ClassificationResult,
    CorrectDelta,
    CreateDelta,
    ReaffirmDelta,
    ResolvedDelta,
    ResolveDelta,
    ResolvedEvidence,
    RetractDelta,
)
from tests.evaluation.live_context.cases import EvaluationPins
from tests.evaluation.live_context.matching import ActualUnit


def actual_units(
    result: ClassificationResult, candidates: tuple[CandidateHead, ...]
) -> tuple[ActualUnit, ...]:
    targets = {candidate.candidate_id.to_string(): candidate for candidate in candidates}
    units: list[ActualUnit] = []
    for delta in result.deltas:
        if isinstance(delta, CreateDelta):
            units.append(
                _actual(
                    delta.operation.value, delta.result_kind.value, delta.content, delta.evidence
                )
            )
            continue
        target = targets.get(delta.target_candidate_id.to_string())
        if target is None:
            raise ValueError("ClassificationResult가 snapshot에 없는 target을 가리킵니다")
        if isinstance(delta, ResolveDelta):
            units.extend(
                _actual(
                    delta.operation.value,
                    resolved.result_kind.value,
                    resolved.content,
                    resolved.evidence,
                    target.ordinal,
                )
                for resolved in delta.results
            )
            continue
        units.append(_target_actual(delta, target))
    return tuple(units)


def validate_result_pins(result: ClassificationResult, pins: EvaluationPins) -> None:
    actual = {
        "modelVersion": result.model_version,
        "promptVersion": result.prompt_version,
        "tokenizerVersion": result.tokenizer_version,
        "shortlistVersion": result.shortlist_version,
    }
    expected = {
        "modelVersion": pins.model_version,
        "promptVersion": pins.prompt_version,
        "tokenizerVersion": pins.tokenizer_version,
        "shortlistVersion": pins.shortlist_version,
    }
    for name, value in expected.items():
        if actual[name] != value:
            raise ValueError(f"{name} pin mismatch")


def _actual(
    operation: str,
    kind: str | None,
    content: str,
    evidence: tuple[ResolvedEvidence, ...],
    target_ordinal: int | None = None,
) -> ActualUnit:
    return ActualUnit(
        operation,
        kind,
        frozenset(item.line.line for item in evidence),
        content,
        target_ordinal,
    )


def _target_actual(delta: ResolvedDelta, target: CandidateHead) -> ActualUnit:
    if isinstance(delta, (AmendDelta, CorrectDelta)):
        return _actual(
            delta.operation.value,
            target.kind.value,
            delta.content,
            delta.evidence,
            target.ordinal,
        )
    if isinstance(delta, (RetractDelta, ReaffirmDelta)):
        return _actual(
            delta.operation.value,
            target.kind.value,
            "",
            delta.evidence,
            target.ordinal,
        )
    raise TypeError(f"지원하지 않는 resolved delta입니다: {type(delta).__name__}")
