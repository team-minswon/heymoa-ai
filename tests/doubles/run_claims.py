"""분석 실행 저장소의 `update` · `try_update` 에 넘기는 규칙입니다. 서비스가 넘기는 것과 같은 모양입니다."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from heymoa.application.identifiers.tsid import Tsid

__all__ = [
    "claim",
    "drop",
    "drops",
    "interrupt",
    "interrupt_expired",
    "reclaim_expired",
    "releases",
    "renew",
    "renews",
    "unclaim",
]

Change = Callable[[Any, datetime], Any]


def claim(worker: Tsid, seconds: float) -> Change:
    return lambda run, now: run.claim(worker, now + timedelta(seconds=seconds))


def unclaim(worker: Tsid) -> Change:
    return lambda run, _: run.unclaim(worker)


def renew(worker: Tsid, seconds: float) -> Change:
    return lambda run, now: run.renew_claim(worker, now + timedelta(seconds=seconds))


def drop(worker: Tsid) -> Change:
    return lambda run, now: run.drop_claim(worker, now)


def interrupt(worker: Tsid) -> Change:
    return lambda run, _: run.interrupt(worker)


def reclaim_expired(run: Any, now: datetime) -> Any:
    return run.reclaim_expired(now)


def interrupt_expired(run: Any, now: datetime) -> Any:
    return run.interrupt_expired(now)


def releases(before: Any, change: Change) -> bool:
    """이 규칙이 담당을 놓는(`unclaim`) 것인가입니다. 실패 주입 대역이 그 쓰기만 골라 막습니다."""
    after = _apply(before, change)
    return after is not None and before.claimed_by is not None and after.claimed_by is None


def drops(before: Any, change: Change) -> bool:
    """이 규칙이 담당 기한만 지금으로 당기는(`drop_claim`) 것인가입니다."""
    after = _apply(before, change)
    return (
        after is not None
        and after.claimed_by == before.claimed_by is not None
        and after.claimed_until != before.claimed_until
    )


def renews(before: Any, change: Change) -> bool:
    """이 규칙이 담당 기한을 뒤로 늘리는(`renew_claim`) 것인가입니다. `drops` 는 지금으로 당깁니다."""
    after = _apply(before, change)
    return (
        after is not None
        and after.claimed_by == before.claimed_by is not None
        and before.claimed_until is not None
        and after.claimed_until is not None
        and after.claimed_until > before.claimed_until
    )


def _apply(before: Any, change: Change) -> Any:
    try:
        return change(before, datetime.now(UTC))
    except Exception:  # noqa: BLE001 — 판별만 합니다. 규칙의 충돌은 실제 쓰기가 올립니다
        return None
