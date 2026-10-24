from abc import ABC, abstractmethod

__all__ = ["ChatTitleModel", "ChatTitleModelError"]


class ChatTitleModelError(Exception):
    """모델이 답하지 못했습니다. 부르는 쪽은 제목 없이 끝냅니다."""


class ChatTitleModel(ABC):
    """첫 질문·답으로 제목 후보 한 줄을 받습니다. 다듬기는 부르는 쪽이 합니다."""

    @abstractmethod
    async def draft(self, question: str, answer: str) -> str:
        """모델이 낸 글을 그대로 돌려줍니다. `answer` 는 비어 있을 수 있습니다.

        Raises:
            ChatTitleModelError: 호출·응답이 실패했습니다.
        """
