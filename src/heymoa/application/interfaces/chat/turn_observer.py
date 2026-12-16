from collections.abc import Callable
from typing import Literal, get_args

__all__ = ["STOP_PATHS", "TURN_END_REASONS", "StopPath", "TurnEnd", "TurnObserver"]

type TurnEnd = Literal[
    "completed",
    "stopped_notify",
    "stopped_sweep",
    "stopped_write",
    "failed",
    "timeout",
    "drain_cut",
    "lease_lost",
]
"""턴이 끝난 이유입니다. 지표 라벨로 쓰는 닫힌 집합입니다.

`stopped_notify` 는 취소 알림으로, `stopped_sweep` 은 주기 확인으로 중지를 본 턴입니다.
"""

TURN_END_REASONS: tuple[str, ...] = get_args(TurnEnd.__value__)

type StopPath = Literal["notify", "sweep"]
"""중지를 알게 된 길입니다. 알림(`notify`)과 취소 키 주기 확인(`sweep`)입니다."""

STOP_PATHS: tuple[str, ...] = get_args(StopPath.__value__)


class TurnObserver:
    """채팅 턴의 끝과 중지를 보고받습니다. 기본 구현은 아무것도 하지 않습니다.

    구현은 예외를 삼켜 본 기능을 막지 않습니다.
    """

    def bind(self, running: Callable[[], int], capacity: int | None) -> None:
        """도는 턴 수를 읽는 함수와 입장 상한을 받습니다. 상한이 없으면 `capacity` 는 `None` 입니다."""

    def ended(self, reason: TurnEnd) -> None:
        """턴 하나가 끝났음을 보고받습니다."""

    def stopped(self, lag_seconds: float) -> None:
        """중지를 본 때부터 턴이 취소로 끝난 때까지 걸린 시간을 보고받습니다."""

    def detected(self, path: StopPath, lag_seconds: float) -> None:
        """server 가 취소 키를 세운 때부터 이 프로세스가 중지를 본 때까지 걸린 시간을 보고받습니다. 두 시계의 차이가 섞입니다."""

    def watch_failed(self, path: StopPath) -> None:
        """취소 알림 구독이나 취소 키 주기 조회가 예외로 실패했음을 보고받습니다."""
