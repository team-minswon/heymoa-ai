from dataclasses import dataclass
from enum import StrEnum

from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["PrecisionJudgement", "PrecisionVerdict"]


class PrecisionVerdict(StrEnum):
    KEEP = "KEEP"
    RECLASSIFY = "RECLASSIFY"
    DROP = "DROP"


@dataclass(frozen=True, slots=True)
class PrecisionJudgement:
    """정밀 판정이 새 명제 하나에 낸 판정입니다. `kind` 는 종류를 바꿀 때만 씁니다."""

    verdict: PrecisionVerdict
    kind: ProposalKind | None = None
