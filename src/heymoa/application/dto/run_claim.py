"""회의·프로젝트 분석 실행이 함께 쓰는 담당 규칙입니다."""

from collections.abc import Callable
from datetime import datetime

__all__ = ["holds_claim", "take_expired"]


def holds_claim(expires_at: datetime | None, now: datetime) -> bool:
    """소유자가 아직 담당을 쥐고 있는지 판정합니다. 담당 기한이 없으면 끊긴 실행으로 봅니다."""
    return expires_at is not None and now < expires_at


def take_expired[R](
    run: R, running: bool, expires_at: datetime | None, now: datetime, take: Callable[[], R]
) -> R | None:
    """담당 기한이 지난 실행만 `take` 로 넘겨받습니다.

    Returns:
        실행 중이 아니면 `run` 을, 담당 기한이 남았으면 None 을, 넘겨받았으면 `take()` 의 결과를 돌려줍니다.
    """
    if not running:
        return run
    if holds_claim(expires_at, now):
        return None
    return take()
