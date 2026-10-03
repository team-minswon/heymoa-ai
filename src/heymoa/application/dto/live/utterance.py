from dataclasses import dataclass

from heymoa.application.identifiers.tsid import Tsid

__all__ = ["UtteranceDto"]


@dataclass(frozen=True, slots=True)
class UtteranceDto:
    """전사의 한 줄입니다. 앞 맥락이든 이번 발화든 명제의 근거든 **같은 모양**입니다.

    모델에게 보이는 번호는 여기 없습니다. 번호는 `ModelInput` 안의 자리이고, 이 값은
    어느 자리에 놓여도 같은 발화입니다.
    """

    segment_id: Tsid
    sequence: int
    text: str
    started_at_ms: int | None
