"""도는 루프의 같은 실패를 접어 찍고, 오래 이어지면 한 번 올립니다."""

import logging
from collections import OrderedDict
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from heymoa.application.interfaces.live.errors import LiveContextError, LiveRetryableError
from heymoa.application.services.failure_sites import failure_where

__all__ = ["FailureStreaks", "RepeatedFailureLog", "Settled", "level_by_transience"]

ESCALATE_AFTER_SECONDS = 60.0
"""일시 실패가 이만큼 끊김 없이 이어지면 ERROR 로 올립니다. 배포 창에 나는 짧은 실패는
넘기고 지속 장애는 1분 안에 경보에 닿게 하는 값이라, lane 마다 달리 둘 이유가 없습니다."""

_TRANSIENT = (LiveRetryableError, TimeoutError, ConnectionError)
"""다음 주기가 그대로 다시 받으면 풀리는 실패입니다. httpx 전송 실패는 어댑터가
`LiveRetryableError` 로 옮겨 옵니다."""


_TRANSIENT_NAMES = frozenset({"TimeoutError"})
"""바깥 라이브러리가 같은 이름으로 내는 시한 초과입니다. DB 연결 풀 대기 시한이 이 이름으로 오고,
이 층은 그 라이브러리를 모릅니다."""


def level_by_transience(error: Exception) -> int:
    transient = isinstance(error, _TRANSIENT) or type(error).__name__ in _TRANSIENT_NAMES
    return logging.WARNING if transient else logging.ERROR


@dataclass(slots=True)
class _Streak:
    error_type: type[Exception]
    since: float
    escalated: bool
    last: float
    failures: int = 1


@dataclass(frozen=True, slots=True)
class Settled:
    """조용해져 푼 장애 하나입니다. 마지막 실패의 종류와 이어진 실패 수·첫 실패부터 마지막까지의 초입니다."""

    error_type: str
    failures: int
    seconds: float


@dataclass(frozen=True, slots=True)
class StreakLine:
    """이번 실패를 찍을 수준입니다. 60초를 넘겨 올린 줄이면 이어진 초가 붙습니다."""

    level: int
    failing_seconds: float | None = None


class FailureStreaks:
    """키마다 이어진 실패를 세고 무엇을 찍을지 정합니다. 접기 규칙은 이 한 곳에 있습니다.

    처음과 유형이 바뀔 때만 찍고, 첫 실패부터 60초가 지나면 ERROR 를 한 번 냅니다.
    **풀리는 것은 부르는 쪽이 알립니다.** 성공이면 `clear`, 주기 대상에서 빠진 키는
    `retain` — 빠진 동안은 실패한 것이 아니라서 돌아온 뒤의 실패는 새로 셉니다.
    """

    def __init__(
        self,
        *,
        level_of: Callable[[Exception], int],
        monotonic: Callable[[], float],
        max_keys: int | None = None,
    ) -> None:
        self._level_of = level_of
        self._monotonic = monotonic
        self._max_keys = max_keys
        self._streaks: OrderedDict[str, _Streak] = OrderedDict()

    def count_failure(self, key: str, error: Exception) -> StreakLine | None:
        """실패 하나를 세고, 찍어야 하면 그 수준을 돌려줍니다. 접을 실패면 `None` 입니다."""
        now = self._monotonic()
        error_type = type(error)
        streak = self._streaks.get(key)
        if streak is None:
            level = self._level_of(error)
            self._streaks[key] = _Streak(error_type, now, level >= logging.ERROR, now)
            self._evict()
            return StreakLine(level)
        streak.failures += 1
        streak.last = now
        failing = now - streak.since
        if not streak.escalated and failing >= ESCALATE_AFTER_SECONDS:
            streak.escalated = True
            streak.error_type = error_type
            return StreakLine(logging.ERROR, failing)
        if streak.error_type == error_type:
            return None
        streak.error_type = error_type
        level = self._level_of(error)
        streak.escalated = streak.escalated or level >= logging.ERROR
        return StreakLine(level)

    def clear(self, key: str) -> int:
        """키의 실패를 풀고 이어졌던 실패 수를 돌려줍니다. 실패 중이 아니었으면 0 입니다."""
        streak = self._streaks.pop(key, None)
        return 0 if streak is None else streak.failures

    def settle(self, key: str, *, quiet_seconds: float) -> Settled | None:
        """`quiet_seconds` 동안 실패가 없었으면 키를 풀고 그 장애를 돌려줍니다. 아니면 None 입니다.

        성공 한 번에 풀지 않아, 실패와 성공이 번갈아 오는 동안은 한 장애로 접힙니다.
        """
        streak = self._streaks.get(key)
        if streak is None or self._monotonic() - streak.last < quiet_seconds:
            return None
        del self._streaks[key]
        return Settled(streak.error_type.__name__, streak.failures, streak.last - streak.since)

    def retain(self, keys: Iterable[str]) -> None:
        kept = set(keys)
        for key in [key for key in self._streaks if key not in kept]:
            del self._streaks[key]

    def _evict(self) -> None:
        # 밀려난 키는 다음 실패를 새 실패로 냅니다. 상한만큼 회의가 동시에 실패하는 규모에선 승격도 못 합니다.
        while self._max_keys is not None and len(self._streaks) > self._max_keys:
            self._streaks.popitem(last=False)


class RepeatedFailureLog:
    """`FailureStreaks` 가 정한 줄을 한 메시지로 찍습니다."""

    def __init__(
        self,
        logger: logging.Logger,
        message: str,
        *,
        level_of: Callable[[Exception], int],
        monotonic: Callable[[], float],
        max_keys: int | None = None,
    ) -> None:
        self._logger = logger
        self._message = message
        self._streaks = FailureStreaks(level_of=level_of, monotonic=monotonic, max_keys=max_keys)

    def record(self, key: str, error: Exception, **extra: str) -> None:
        line = self._streaks.count_failure(key, error)
        if line is not None:
            self._emit(line, error, extra)

    def clear(self, key: str) -> None:
        self._streaks.clear(key)

    def retain(self, keys: Iterable[str]) -> None:
        self._streaks.retain(keys)

    def _emit(self, line: StreakLine, error: Exception, extra: dict[str, str]) -> None:
        failing = line.failing_seconds
        suffix = "" if failing is None else f" failing_seconds={failing:.0f}"
        self._logger.log(
            line.level,
            "%s: error_type=%s cause=%s%s %s",
            self._message,
            type(error).__name__,
            _describe_cause(error),
            suffix,
            failure_where(error),
            extra=extra,
        )


def _describe_cause(error: Exception) -> str:
    """상태 코드나 감싼 예외의 이름만 냅니다. 메시지는 사용자 글이나 SQL 값을 실을 수 있습니다."""
    if isinstance(error, LiveContextError) and error.status is not None:
        return f"status={error.status}"
    cause = error.__cause__
    return type(cause).__name__ if cause is not None else "-"
