"""정밀 판정: 추출이 낸 새 결정·할 일·현안을 판정대로 남기고, 종류를 바꾸고, 버립니다.

추출은 재현율을 맡고 여기는 정밀도를 맡습니다. **판정이 없는 명제는 남깁니다** — 판정 호출이
실패했거나, 상한을 넘어 싣지 못했거나, 모델이 그 항목을 빠뜨렸거나 틀리게 낸 경우입니다.
거르는 단계가 명제를 잃게 두지 않습니다.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

from heymoa.application.dto.live import ChangeDto, ClassificationResultDto, DroppedDto
from heymoa.application.policies.classification import PrecisionJudgeSpec
from heymoa.domain.value_objects.change import DropReason, Operation
from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = [
    "PrecisionJudgement",
    "PrecisionOutcome",
    "PrecisionVerdict",
    "apply_judgements",
    "select_precision_items",
]


class PrecisionVerdict(StrEnum):
    KEEP = "KEEP"
    RECLASSIFY = "RECLASSIFY"
    DROP = "DROP"


@dataclass(frozen=True, slots=True)
class PrecisionJudgement:
    """정밀 판정이 새 명제 하나에 낸 판정입니다. `kind` 는 종류를 바꿀 때만 씁니다."""

    verdict: PrecisionVerdict
    kind: ProposalKind | None = None


@dataclass(frozen=True, slots=True)
class PrecisionOutcome:
    """판정 뒤의 결과와 판정 수입니다. 관측은 이것을 그립니다."""

    result: ClassificationResultDto
    kept: int = 0
    changed: int = 0
    dropped: int = 0
    error: str | None = None
    """판정 호출이 실패한 사유입니다. 실패하면 결과는 추출 그대로입니다."""
    skipped: str | None = None
    """판정을 마치지 못한 사유입니다. `cancelled` 는 바깥 취소(대개 cycle 모델 마감)이고, 결과는 추출 그대로입니다."""


def select_precision_items(
    result: ClassificationResultDto, policy: PrecisionJudgeSpec
) -> tuple[ChangeDto, ...]:
    """판정할 새 명제를 출력 순서대로 상한까지 고릅니다. 기존 명제를 바꾸는 변경은 안 봅니다."""
    picked = tuple(
        change
        for change in result.changes
        if change.operation is Operation.CREATE and change.kind in policy.judged_kinds
    )
    return picked[: policy.max_items]


def apply_judgements(
    result: ClassificationResultDto,
    items: Sequence[ChangeDto],
    judgements: Mapping[int, PrecisionJudgement],
) -> PrecisionOutcome:
    """`judgements` 의 키는 `items` 안의 1부터 세는 번호입니다. 모델에게 보인 번호와 같습니다."""
    numbered = {
        change.output_ordinal: judgements.get(number) for number, change in enumerate(items, 1)
    }
    changes: list[ChangeDto] = []
    drops = list(result.drops)
    kept = changed = dropped = 0
    for change in result.changes:
        judgement = numbered.get(change.output_ordinal) if change in items else None
        if judgement is None:
            changes.append(change)
        elif judgement.verdict is PrecisionVerdict.DROP:
            drops.append(
                DroppedDto(change.output_ordinal, DropReason.SCREENED_PRECISION, change.content)
            )
            dropped += 1
        elif _is_reclassification(change, judgement):
            changes.append(replace(change, kind=judgement.kind))
            changed += 1
        else:
            changes.append(change)
            kept += 1
    return PrecisionOutcome(
        replace(result, changes=tuple(changes), drops=tuple(drops)), kept, changed, dropped
    )


def _is_reclassification(change: ChangeDto, judgement: PrecisionJudgement) -> bool:
    return (
        judgement.verdict is PrecisionVerdict.RECLASSIFY
        and judgement.kind is not None
        and judgement.kind is not change.kind
    )
