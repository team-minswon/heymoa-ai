from dataclasses import dataclass

from heymoa.application.dto.live.shortlisted_proposal import ShortlistedProposalDto
from heymoa.application.dto.live.utterance import UtteranceDto
from heymoa.application.identifiers.ordinals import OrdinalTable

__all__ = ["ModelInputDto"]


@dataclass(frozen=True, slots=True)
class ModelInputDto:
    """모델이 한 주기에 본 것 전부입니다. 순서가 곧 번호입니다.

    `batch[i]` 가 줄 `i+1`, `proposals[j]` 가 슬롯 `j+1`, `window[k]` 가 앞 맥락 줄 `k+1` 입니다.
    앞 맥락은 배치와 다른 번호 공간입니다.
    """

    window: tuple[UtteranceDto, ...]
    batch: tuple[UtteranceDto, ...]
    proposals: tuple[ShortlistedProposalDto, ...]
    unindexed: int = 0
    """`proposals` 중 색인에 없어 식별자 축으로만 뽑힌 명제 수입니다."""

    over_budget: int = 0
    """토큰 예산에 밀려 슬롯을 받지 못한 명제 수입니다."""

    def lines(self) -> OrdinalTable[UtteranceDto]:
        """이번 발화의 줄 번호표입니다."""
        return OrdinalTable(self.batch)

    def window_lines(self) -> OrdinalTable[UtteranceDto]:
        """앞 맥락의 줄 번호표입니다. 이번 발화와 다른 번호 공간입니다."""
        return OrdinalTable(self.window)

    def slots(self) -> OrdinalTable[ShortlistedProposalDto]:
        """명제의 슬롯 번호표입니다."""
        return OrdinalTable(self.proposals)

    def utterance_at(self, line: int) -> UtteranceDto | None:
        """모델이 적은 줄 번호(1..N)의 발화를 찾습니다. 범위 밖이면 `None` 을 돌려줍니다."""
        return self.lines().item_at(line)

    def window_at(self, line: int) -> UtteranceDto | None:
        """모델이 적은 앞 맥락 줄 번호(1..N)의 발화를 찾습니다. 범위 밖이면 `None` 을 돌려줍니다."""
        return self.window_lines().item_at(line)

    def proposal_at(self, slot: int) -> ShortlistedProposalDto | None:
        """모델이 적은 슬롯 번호(1..N)의 명제를 찾습니다. 범위 밖이면 `None` 을 돌려줍니다."""
        return self.slots().item_at(slot)
