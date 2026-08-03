"""평가 실행을 한 번만 하고, 키가 없으면 멈춥니다.

`conftest.py`에 두지 않습니다. 여기 있는 것을 단위 테스트가 import하는데, conftest에
두면 분석기와 챗봇 하네스가 통째로 딸려 옵니다.
"""

from collections.abc import Awaitable, Callable

import pytest

__all__ = ["MISSING_KEY", "Once", "require_api_key"]

MISSING_KEY = "LLM_API_KEY가 없습니다. `-m eval`은 실제 모델을 부르는 계층입니다"
"""건너뛰지 않고 실패합니다. 조용히 초록이 되면 아무도 안 도는 것을 도는 줄 압니다."""


def require_api_key(key: str) -> None:
    """키가 없으면 그 자리에서 실패시킵니다."""
    if not key:
        pytest.fail(MISSING_KEY)


class Once[K, V]:
    """키 하나당 한 번만 돌립니다. **성공이든 실패든** 결과를 기억합니다.

    성공만 기억하면 실패한 케이스가 소비자 수만큼 다시 과금됩니다. 대신 일시적인
    오류도 세션 끝까지 못 박힙니다. 되돌리는 조건은
    `docs/issues/APP-352-eval-coverage/spec.md`에 있습니다.

    **소비자가 순서대로 부르는 것을 전제합니다.** 같은 키를 동시에 부르면 두 번 돌아
    과금이 배가 됩니다. 동시에 부르는 자리를 만들 거라면 여기부터 고치세요.
    """

    def __init__(self) -> None:
        self._results: dict[K, tuple[V | None, Exception | None]] = {}

    async def run(self, key: K, make: Callable[[], Awaitable[V]]) -> V:
        if key not in self._results:
            try:
                self._results[key] = (await make(), None)
            except Exception as exc:  # noqa: BLE001 — 실패도 결과입니다. 다시 안 태웁니다.
                self._results[key] = (None, exc)
        value, error = self._results[key]
        if error is not None:
            raise error
        assert value is not None
        return value
