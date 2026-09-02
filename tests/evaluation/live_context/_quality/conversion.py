from heymoa.application.dto.live import Citation, ModelInput
from heymoa.application.dto.live_context import CandidateHead, ClassificationResult
from heymoa.domain.value_objects.live_context import Operation
from tests.evaluation.live_context.cases import EvaluationPins
from tests.evaluation.live_context.matching import ActualUnit


def actual_units(
    result: ClassificationResult, candidates: tuple[CandidateHead, ...]
) -> tuple[ActualUnit, ...]:
    targets = {candidate.candidate_id.to_string(): candidate for candidate in candidates}
    units: list[ActualUnit] = []
    for change in result.changes:
        if change.target is None:
            assert change.kind is not None
            units.append(
                _actual(
                    change.operation.value,
                    change.kind.value,
                    change.content or "",
                    change.citations,
                    result.model_input,
                )
            )
            continue
        target = targets.get(change.target.id.to_string())
        if target is None:
            raise ValueError("ClassificationResult가 snapshot에 없는 target을 가리킵니다")
        if change.operation is Operation.RESOLVE:
            units.extend(
                _actual(
                    change.operation.value,
                    resolved.kind.value,
                    resolved.content,
                    resolved.citations,
                    result.model_input,
                    target.ordinal,
                )
                for resolved in change.results
            )
            continue
        units.append(
            _actual(
                change.operation.value,
                target.kind.value,
                change.content or "",
                change.citations,
                result.model_input,
                target.ordinal,
            )
        )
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
    citations: tuple[Citation, ...],
    model_input: ModelInput,
    target_ordinal: int | None = None,
) -> ActualUnit:
    """평가 케이스의 줄 번호는 앞 맥락과 이번 발화를 한 번호 공간으로 셉니다."""
    lines = {
        (u.segment_id.to_string(), u.sequence): number
        for number, u in enumerate((*model_input.window, *model_input.batch), start=1)
    }
    return ActualUnit(
        operation,
        kind,
        frozenset(
            lines[(item.utterance.segment_id.to_string(), item.utterance.sequence)]
            for item in citations
        ),
        content,
        target_ordinal,
    )
