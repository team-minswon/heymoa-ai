"""회의·프로젝트 분석 실행이 같이 쓰는 담당 규칙입니다.

담당은 시작 때 한 번 적고 늘리지 않습니다. 이 시각을 넘긴 실행은 소유자가 죽은 것이고 다른 태스크가
넘겨받습니다(ADR 2026-09-29-analysis-run-lease). 판정 시각은 보관소가 DB 시계로 넘깁니다.
"""

from collections.abc import Callable
from datetime import datetime

__all__ = ["holds_claim", "take_expired"]


def holds_claim(expires_at: datetime | None, now: datetime) -> bool:
    """소유자가 아직 담당을 쥐고 있는지입니다. 담당 기한이 없는 옛 기록은 끊긴 실행으로 봅니다."""
    return expires_at is not None and now < expires_at


def take_expired[R](
    run: R, running: bool, expires_at: datetime | None, now: datetime, take: Callable[[], R]
) -> R | None:
    """담당 기한이 지난 실행만 `take` 로 넘겨받습니다. 담당 기한이 남았으면 None, 실행 중이 아니면 그대로입니다."""
    if not running:
        return run
    if holds_claim(expires_at, now):
        return None
    return take()
