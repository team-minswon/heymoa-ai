from abc import ABC, abstractmethod
from dataclasses import dataclass

from heymoa.domain.value_objects.search import NoteScopeVo

__all__ = ["FoundProposalDto", "ProposalReader"]


@dataclass(frozen=True, slots=True)
class FoundProposalDto:
    """검색 색인이 가리킨 명제의 판입니다. 지금 유효한지와 내용은 server 에서 읽습니다."""

    note_id: str
    proposal_id: str
    revision: int


class ProposalReader(ABC):
    """회의 중에 정리된 명제를 뜻으로 찾습니다."""

    @abstractmethod
    async def find_similar(
        self, scope: NoteScopeVo, query: str, limit: int
    ) -> list[FoundProposalDto]:
        """범위 안의 명제를 가까운 순으로 돌려줍니다. 범위 밖 회의의 명제는 나오지 않습니다.

        Raises:
            SearchUnavailableError: 찾지 못했을 때입니다.
        """
