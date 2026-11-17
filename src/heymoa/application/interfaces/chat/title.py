from abc import ABC, abstractmethod

__all__ = ["ChatTitleModel", "ChatTitleModelError"]


class ChatTitleModelError(Exception):
    """제목 모델이 답하지 못했습니다."""


class ChatTitleModel(ABC):
    """첫 질문과 답으로 채팅 제목 후보 한 줄을 받습니다."""

    @abstractmethod
    async def draft(self, question: str, answer: str) -> str:
        """모델이 낸 제목 후보를 다듬지 않고 돌려줍니다.

        Args:
            answer: 첫 답입니다. 비어 있을 수 있습니다.

        Raises:
            ChatTitleModelError: 호출이나 응답이 실패했습니다.
        """
