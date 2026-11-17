"""추출이 낸 새 결정·할 일·현안을 정밀 판정대로 남기거나, 종류를 바꾸거나, 버립니다. 판정이 없는 명제는 남깁니다."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from enum import StrEnum

from heymoa.application.dto.live import ChangeDto, ClassificationResultDto, DroppedDto
from heymoa.application.policies.classification import PrecisionJudgeSpec
from heymoa.domain.value_objects.proposals.change import DropReason, Operation
from heymoa.domain.value_objects.proposals.proposal import ProposalKind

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
    """판정 뒤의 결과와 판정 수입니다."""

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
    """판정을 새 명제에 적용합니다.

    Args:
        judgements: `items` 안의 1부터 세는 번호(모델에게 보인 번호)를 키로 한 판정입니다.
    """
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
