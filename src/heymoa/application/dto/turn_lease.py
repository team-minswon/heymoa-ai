"""체크포인트 자식 태스크도 같은 실행 임대의 소유권 상실을 봅니다."""

import time
from contextvars import ContextVar
from dataclasses import dataclass

from heymoa.domain.exceptions import DomainError

__all__ = ["TurnLease", "TurnExecution", "CURRENT_TURN_LEASE", "CURRENT_TURN_EXECUTION"]


@dataclass
class TurnLease:
    chat_id: str
    turn_id: str
    token: str
    valid_until: float
    lost: bool = False
    closed: bool = False

    def require_live(self) -> None:
        if self.lost or time.monotonic() >= self.valid_until:
            raise DomainError("채팅 실행 잠금을 잃어 쓰기를 중단했습니다")


CURRENT_TURN_LEASE: ContextVar[TurnLease | None] = ContextVar("turn_lease", default=None)


@dataclass
class TurnExecution:
    token: str
    lease: TurnLease | None = None
    lost: bool = False
    heartbeat_closed: bool = False


CURRENT_TURN_EXECUTION: ContextVar[TurnExecution | None] = ContextVar(
    "turn_execution", default=None
)
