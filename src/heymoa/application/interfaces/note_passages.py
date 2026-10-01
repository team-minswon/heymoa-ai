from abc import ABC, abstractmethod

from heymoa.application.dto.notes import NoteSnapshot, Passage, PassageBudget

__all__ = ["NotePassages"]


class NotePassages(ABC):
    """회의 하나 안에서 질의에 맞는 대목을 찾는 능력입니다. 무엇으로 찾는지는 구현이 정합니다.

    단계마다 구현만 갈아끼웁니다(`docs/design/agent-graphs.md` 「긴 회의록 읽기」).
    """

    @abstractmethod
    async def find_passages(
        self, snapshot: NoteSnapshot, query: str, budget: PassageBudget
    ) -> list[Passage]:
        """찾은 대목을 시간순으로 돌려줍니다. 못 찾으면 빈 목록입니다.

        같은 대상에 대한 말이 여러 번 나오면 모두 싣습니다. 번복이 보여야 나중 값을 고릅니다.
        대목에 실린 발화의 글자 합은 `budget.chars` 를 넘지 않습니다.
        """
