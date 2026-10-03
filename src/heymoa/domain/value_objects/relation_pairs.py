"""한 명제 쌍에 관계가 둘 이상 나왔을 때의 정책입니다.

한 쌍에 관계 하나라는 전제를 두지 않습니다. 원인 설명이면서 대응이 아닌 경우처럼 배타인 겹침과,
진행 보고이면서 근거인 경우처럼 함께 맞는 겹침이 모두 있기 때문입니다.
"""

from dataclasses import dataclass
from enum import StrEnum

from heymoa.domain.value_objects.proposal import ProposalKind

__all__ = ["PairPolicyVo", "PairResolution"]


class PairResolution(StrEnum):
    COEXIST = "COEXIST"
    PREFER = "PREFER"
    REVIEW = "REVIEW"
    """둘 다 보류하고 재확인으로 보냅니다."""


@dataclass(frozen=True, slots=True)
class PairPolicyVo:
    kinds: frozenset[str]
    target_kinds: frozenset[ProposalKind]
    """비어 있으면 모든 도착 종류에 적용합니다."""
    resolution: PairResolution
    keep: str | None = None

    def __post_init__(self) -> None:
        if len(self.kinds) < 2:
            raise ValueError("겹침 정책은 관계 종류 둘 이상에 겁니다")
        prefers = self.resolution is PairResolution.PREFER
        if (prefers and self.keep not in self.kinds) or (not prefers and self.keep is not None):
            raise ValueError("PREFER 에만 keep 이 있고, keep 은 겹친 종류 중 하나입니다")

    def applies(self, kinds: frozenset[str], target_kind: ProposalKind) -> bool:
        return kinds == self.kinds and (not self.target_kinds or target_kind in self.target_kinds)
