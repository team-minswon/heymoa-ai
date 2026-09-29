from abc import ABC, abstractmethod
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from heymoa.application.dto.json_value import JsonValue

__all__ = ["JudgeQuestion", "JudgeUnavailableError", "PropositionJudge"]


@dataclass(frozen=True, slots=True)
class JudgeQuestion:
    """예/아니오로 답할 물음 하나입니다. 기준 문장 둘이 참과 거짓을 가릅니다."""

    key: str
    instruction: str
    holds: str
    not_holds: str


class JudgeUnavailableError(Exception):
    """판정자가 답하지 못했습니다. 부르는 쪽은 전부 통과로 읽고 lane 을 계속 돌립니다."""


class PropositionJudge(ABC):
    """회의 전사를 앞에 두고 물음 묶음에 한 번에 답합니다. 명제 필터와 관계 판정이 같이 씁니다."""

    @abstractmethod
    async def score(
        self, state: Mapping[str, JsonValue], questions: Sequence[JudgeQuestion]
    ) -> Mapping[str, float]:
        """물음마다 「참」 쪽 점수(0~1)를 돌려줍니다. 점수는 확률이 아니라 순위로 읽습니다.

        Args:
            state: 판정자가 읽을 재료입니다. 전사·명제 본문처럼 이름 붙은 칸으로 줍니다.

        Raises:
            JudgeUnavailableError: 호출·응답이 실패했습니다.
        """
