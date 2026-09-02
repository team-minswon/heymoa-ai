from dataclasses import dataclass

from heymoa.application.dto.live.shortlisted_proposal import ShortlistedProposal
from heymoa.application.dto.live.utterance import Utterance

__all__ = ["ModelInput"]


@dataclass(frozen=True, slots=True)
class ModelInput:
    """모델이 한 주기에 본 것 전부입니다. **순서가 곧 번호입니다.**

    `batch[i]` 가 줄 `i+1`, `proposals[j]` 가 슬롯 `j+1` 입니다. 모델 출력의 지역 번호를
    id 로 되돌리는 표는 따로 없고 이 객체 자체입니다. 렌더와 해석이 같은 객체를 보므로
    번호가 어긋날 자리가 없습니다.

    `window` 는 앞 맥락입니다. 번호가 없고 모델이 가리킬 수 없습니다.
    """

    window: tuple[Utterance, ...]
    batch: tuple[Utterance, ...]
    proposals: tuple[ShortlistedProposal, ...]
    unindexed: int = 0
    """`proposals` 중 색인이 몰라 검색 축 없이 식별자 축으로만 선 명제 수입니다.

    **상시로 뜨면 피드 주기를 줄여야 한다는 신호입니다.** 검색 축이 비면 이번 발화와
    닮아서 뽑히는 길이 막혀, 그 명제를 겨냥한 정정이 새 명제로 중복됩니다.
    """

    def utterance_at(self, line: int) -> Utterance | None:
        """모델이 적은 줄 번호(1..N)의 발화입니다. 범위 밖이면 `None` 입니다."""
        return self.batch[line - 1] if 1 <= line <= len(self.batch) else None

    def proposal_at(self, slot: int) -> ShortlistedProposal | None:
        """모델이 적은 슬롯 번호(1..N)의 명제입니다. 범위 밖이면 `None` 입니다."""
        return self.proposals[slot - 1] if 1 <= slot <= len(self.proposals) else None
