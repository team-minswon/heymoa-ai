"""Codex 대역 호출에 시간 제한을 겁니다. 응답 없이 멈춘 호출 하나가 회차 전체를 붙잡지 않게 합니다.

시간이 지나면 그 호출은 실패로 끝나고, 부르는 쪽은 실패한 묶음·바퀴로 처리합니다(호출 실패율에 셉니다).
"""

import asyncio
import sys
import time
from typing import Any

__all__ = ["Timed", "note"]

CALL_SECONDS = 240
"""teacher(gpt-6-sol medium)가 600줄 회의 묶음에 쓰는 시간보다 넉넉하게 둡니다."""


class Timed:
    def __init__(self, model: Any, seconds: float = CALL_SECONDS) -> None:
        self._model = model
        self._seconds = seconds

    def with_structured_output(self, schema: Any, **kwargs: Any) -> "_Bound":
        return _Bound(self._model.with_structured_output(schema, **kwargs), self._seconds)


class _Bound:
    def __init__(self, bound: Any, seconds: float) -> None:
        self._bound = bound
        self._seconds = seconds

    async def ainvoke(self, messages: Any, config: Any = None) -> Any:
        return await asyncio.wait_for(self._bound.ainvoke(messages), self._seconds)


def note(text: str) -> None:
    """진행을 로그에 한 줄 남깁니다. 회차가 길어 어디까지 왔는지 밖에서 봐야 합니다."""
    print(f"{time.strftime('%H:%M:%S')} {text}", file=sys.stderr, flush=True)
