from abc import ABC, abstractmethod
from dataclasses import dataclass

__all__ = ["WebSearch", "WebSearchResult", "WebSearchUnavailableError", "WebSource"]


@dataclass(frozen=True, slots=True)
class WebSource:
    """웹 출처 하나입니다. 검색 제공자가 돌려준 출처 주석에서만 만듭니다."""

    title: str
    url: str
    excerpt: str


@dataclass(frozen=True, slots=True)
class WebSearchResult:
    sources: tuple[WebSource, ...]
    cost: float
    """이 검색 한 번에 든 비용(USD)입니다. 검색과 도구 안 모델 호출을 합친 값입니다."""


class WebSearchUnavailableError(Exception):
    """웹 검색이 답하지 못했습니다."""


class WebSearch(ABC):
    """회의 밖 사실을 웹에서 한 번 찾습니다."""

    @abstractmethod
    async def search(self, query: str) -> WebSearchResult:
        """검색어 하나로 찾아 출처를 돌려줍니다. 검색어 검사는 부르는 쪽이 먼저 합니다.

        Raises:
            WebSearchUnavailableError: 호출이나 응답이 실패했습니다.
        """
