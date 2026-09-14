"""판정자 답의 필드 사이 조건을 호출부가 검사합니다.

계약 초안의 「필드 간 검사」 표와 과제 4 「값이 있어야 하는 조건」을 옮긴 것입니다. 어긴 것마다 사유 한 줄을
돌려주고, 비어 있으면 통과입니다. 번호가 입력에 있다는 검사는 그 번호가 판정을 실제로 지지한다는 보장이
아닙니다 — 그것은 앵커·주입 검증이 봅니다.
"""

from collections.abc import Iterable, Mapping

from benchmarks.grading.claims.model_io.inputs import (
    CoverageInput,
    DecompositionInput,
    LabelInput,
    PairInput,
    RelationInput,
)
from benchmarks.grading.claims.model_io.outputs import (
    ClaimCoverage,
    ClaimDecomposition,
    ClaimLabel,
    CoverageLabel,
    DecomposedClaim,
    JudgedStatus,
    LabelStatus,
    PairComparison,
    RelationLabel,
    RelationValidity,
    SupportLabel,
)

__all__ = [
    "check_coverage",
    "check_decomposition",
    "check_label",
    "check_pair",
    "check_relation",
]

_CITING_SUPPORT = frozenset({SupportLabel.CITED, SupportLabel.ELSEWHERE, SupportLabel.CONTRADICTED})
_CITING_COVERAGE = frozenset({CoverageLabel.COVERED, CoverageLabel.PARTIAL, CoverageLabel.REVERSED})
_CITING_RELATION = frozenset(
    {RelationLabel.VALID, RelationLabel.WRONG_KIND, RelationLabel.WRONG_DIRECTION}
)
"""긍정·반대 라벨입니다. 번호가 하나 이상 있어야 합니다. 나머지 라벨과 판정하지 않은 상태는 빈 목록을 받습니다."""


def check_decomposition(output: ClaimDecomposition, subject: DecompositionInput) -> tuple[str, ...]:
    positions = subject.positions()
    problems = [
        problem
        for index, claim in enumerate(output.claims, start=1)
        for problem in _claim_problems(index, claim, positions)
    ]
    if not output.claims and _is_blank(output.empty_reason):
        problems.append("빈 주장 목록에 이유가 없습니다")
    return tuple(problems)


def check_label(output: ClaimLabel, subject: LabelInput) -> tuple[str, ...]:
    return (
        *_reason_problems(output.reason),
        *_status_problems(output.status is LabelStatus.JUDGED, output.label),
        *_outside(
            "근거 번호", output.evidence_numbers, (piece.number for piece in subject.evidence)
        ),
        *_citing_problems(output.label, output.evidence_numbers, _CITING_SUPPORT),
    )


def check_coverage(output: ClaimCoverage, subject: CoverageInput) -> tuple[str, ...]:
    known = (sentence.number for sentence in subject.sentences)
    return (
        *_reason_problems(output.reason),
        *_status_problems(output.status is JudgedStatus.JUDGED, output.label),
        *_outside("문장 번호", output.sentence_numbers, known),
        *_citing_problems(output.label, output.sentence_numbers, _CITING_COVERAGE),
    )


def check_relation(
    output: RelationValidity, subject: RelationInput, kinds: frozenset[str]
) -> tuple[str, ...]:
    """`kinds` 는 판정자에게 렌더한 종류입니다. 확인된 종류는 그 가운데 제출한 종류와 다른 값이어야 합니다."""
    known = (piece.number for piece in subject.evidence)
    valid = output.label is RelationLabel.VALID
    return (
        *_reason_problems(output.reason),
        *_status_problems(output.status is JudgedStatus.JUDGED, output.label),
        *_outside("근거 번호", output.evidence_numbers, known),
        *_citing_problems(output.label, output.evidence_numbers, _CITING_RELATION),
        *_confirmed_kind_problems(output, subject.kind, kinds),
        *_presence("판단 상태의 적절성", output.judgment_fit, required=valid),
        *_presence(
            "조건의 적절성",
            output.conditions_fit,
            required=valid and subject.family.has_conditions(),
        ),
    )


def check_pair(output: PairComparison, subject: PairInput) -> tuple[str, ...]:
    known = frozenset(line.number for line in subject.transcript)
    criteria = {"사실": output.fact, "빠짐": output.coverage}
    return tuple(
        problem
        for name, criterion in criteria.items()
        for problem in (
            *_reason_problems(criterion.reason, name),
            *_outside(f"{name} 기준의 발화 번호", criterion.lines, known),
        )
    )


def _claim_problems(
    index: int, claim: DecomposedClaim, positions: Mapping[str, frozenset[int]]
) -> list[str]:
    problems = [] if claim.text.strip() else [f"주장 {index} 의 문장이 비었습니다"]
    for origin in claim.origins:
        known = positions.get(origin.source_id)
        if known is None:
            problems.append(f"주장 {index} 가 입력에 없는 원천을 짚었습니다: {origin.source_id}")
            continue
        if not origin.positions:
            problems.append(f"주장 {index} 의 출처 {origin.source_id} 에 위치가 없습니다")
        problems += _outside(f"원천 {origin.source_id} 의 위치", origin.positions, known)
    merged = len(claim.origins) > 1 or any(len(origin.positions) > 1 for origin in claim.origins)
    if merged and _is_blank(claim.merge_reason):
        problems.append(f"주장 {index} 는 합친 주장인데 합친 이유가 없습니다")
    return problems


def _confirmed_kind_problems(
    output: RelationValidity, submitted: str, kinds: frozenset[str]
) -> list[str]:
    confirmed = output.confirmed_kind
    if output.label is not RelationLabel.WRONG_KIND:
        return _presence("확인된 종류", confirmed, required=False)
    if confirmed is None:
        return ["종류가 틀림인데 확인된 종류가 없습니다"]
    if confirmed == submitted or confirmed not in kinds:
        return [f"확인된 종류가 제출 종류와 다른 렌더한 종류가 아닙니다: {confirmed}"]
    return []


def _status_problems(judged: bool, label: object | None) -> list[str]:
    if judged and label is None:
        return ["판정함인데 라벨이 없습니다"]
    if not judged and label is not None:
        return ["판정하지 않은 상태인데 라벨이 있습니다"]
    return []


def _citing_problems(
    label: object | None, numbers: list[int], citing: frozenset[object]
) -> list[str]:
    return (
        [f"{label} 에는 번호가 하나 이상 있어야 합니다"] if label in citing and not numbers else []
    )


def _presence(name: str, value: object | None, *, required: bool) -> list[str]:
    if required and value is None:
        return [f"{name}이 있어야 합니다"]
    if not required and value is not None:
        return [f"{name}은 비어 있어야 합니다"]
    return []


def _outside(name: str, numbers: Iterable[int], known: Iterable[int]) -> list[str]:
    outside = sorted(set(numbers) - set(known))
    return [f"입력에 없는 {name}입니다: {outside}"] if outside else []


def _reason_problems(reason: str, name: str = "") -> list[str]:
    return [f"{name} 이유가 비었습니다".strip()] if not reason.strip() else []


def _is_blank(text: str | None) -> bool:
    return text is None or not text.strip()
