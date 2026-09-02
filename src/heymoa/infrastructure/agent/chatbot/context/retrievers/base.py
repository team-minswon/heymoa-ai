"""리트리버가 지키는 계약.

`Protocol`이 아니라 `ABC`입니다. 구현체가 상속을 명시해서 파일 하나만 열어도 어느
계약을 지키는 코드인지 보입니다 (`spec.md` B절).
"""

from abc import ABC, abstractmethod

from heymoa.infrastructure.runtime import AgentContext

__all__ = ["Retriever"]


class Retriever(ABC):
    @abstractmethod
    async def build_block(self, context: AgentContext) -> str:
        """프롬프트 앞에 붙는 근거입니다. 지시 다음, 이력 앞에 옵니다."""
