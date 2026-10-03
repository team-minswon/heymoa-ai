from abc import ABC, abstractmethod
from dataclasses import dataclass

from heymoa.domain.value_objects.search import NoteScopeVo

__all__ = ["FoundProposalDto", "ProposalReader"]


@dataclass(frozen=True, slots=True)
class FoundProposalDto:
    """어느 회의의 어느 명제인지입니다. 상태·판·내용의 정본은 server 피드라 여기 싣지 않습니다."""

    note_id: str
    proposal_id: str


class ProposalReader(ABC):
    """회의 중에 정리된 명제를 뜻으로 찾는 능력입니다. 무엇으로 찾는지는 구현이 정합니다."""

    @abstractmethod
    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[FoundProposalDto]:
        """범위 안의 명제를 가까운 순으로 돌려줍니다. 범위 밖 회의의 명제는 나오지 않습니다.

        못 찾으면 `SearchUnavailableError` 입니다.
        """
