"""리트리버가 지키는 계약.

`Protocol`이 아니라 `ABC`입니다. 구현체가 상속을 명시해서 파일 하나만 열어도 어느
계약을 지키는 코드인지 보입니다 (`spec.md` B절).
"""

from abc import ABC, abstractmethod

from heymoa.domain.entities.chat import ChatTurn
from heymoa.infrastructure.runtime import AgentContext

__all__ = ["Retriever"]


class Retriever(ABC):
    @abstractmethod
    async def block(self, context: AgentContext) -> str:
        """프롬프트 앞에 붙는 근거입니다. 지시 다음, 이력 앞에 옵니다."""

    @abstractmethod
    def excluded_note(self, turn: ChatTurn) -> str | None:
        """검색에서 뺄 노트입니다.

        이미 통째로 들고 있는 노트를 검색이 또 찾으면 근거가 두 벌이 됩니다.
        뺄 것이 없으면 `None`입니다.
        """
