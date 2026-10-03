from dataclasses import dataclass

from heymoa.application.dto.live.shortlisted_proposal import ShortlistedProposalDto
from heymoa.application.dto.live.utterance import UtteranceDto
from heymoa.application.identifiers.ordinals import OrdinalTable

__all__ = ["ModelInputDto"]


@dataclass(frozen=True, slots=True)
class ModelInputDto:
    """모델이 한 주기에 본 것 전부입니다. **순서가 곧 번호입니다.**

    `batch[i]` 가 줄 `i+1`, `proposals[j]` 가 슬롯 `j+1` 입니다. 렌더와 해석이 같은 번호표
    (`lines`·`window_lines`·`slots`)를 보므로 번호가 어긋날 자리가 없습니다.

    `window[k]` 는 앞 맥락 줄 `k+1` 입니다. 배치와 다른 번호 공간이라 같은 정수가 둘 다에
    있어도, 모델 출력이 어느 배열의 번호인지를 필드로 가르므로 섞이지 않습니다.
    """

    window: tuple[UtteranceDto, ...]
    batch: tuple[UtteranceDto, ...]
    proposals: tuple[ShortlistedProposalDto, ...]
    unindexed: int = 0
    """`proposals` 중 색인이 몰라 검색 축 없이 식별자 축으로만 선 명제 수입니다.

    **상시로 뜨면 피드 주기를 줄여야 한다는 신호입니다.** 검색 축이 비면 이번 발화와
    닮아서 뽑히는 길이 막혀, 그 명제를 겨냥한 정정이 새 명제로 중복됩니다.
    """

    over_budget: int = 0
    """토큰 예산에 밀려 슬롯을 못 받은 명제 수입니다.

    **`unindexed` 와 다른 신호입니다.** 이쪽은 축이 세우기는 했는데 자리가 없어 빠진 것이라,
    상시로 뜨면 예산이나 명제 길이를 봐야 합니다.
    """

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
        """모델이 적은 줄 번호(1..N)의 발화입니다. 범위 밖이면 `None` 입니다."""
        return self.lines().item_at(line)

    def window_at(self, line: int) -> UtteranceDto | None:
        """모델이 적은 앞 맥락 줄 번호(1..N)의 발화입니다. 범위 밖이면 `None` 입니다."""
        return self.window_lines().item_at(line)

    def proposal_at(self, slot: int) -> ShortlistedProposalDto | None:
        """모델이 적은 슬롯 번호(1..N)의 명제입니다. 범위 밖이면 `None` 입니다."""
        return self.slots().item_at(slot)
