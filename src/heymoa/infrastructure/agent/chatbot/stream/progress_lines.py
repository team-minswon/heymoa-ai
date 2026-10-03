"""모델 문장이 없는 두 시점에 고정 진행 줄을 언제 낼지 압니다(APP-848).

탐색 agent 가 보고를 쓰는 동안과 답을 쓰기 직전은 모델이 화면에 할 말을 내지 않는 구간입니다. 여기서 코드가
상태가 바뀐 사실을 한 줄씩 알립니다. 글을 고치지 않고 이벤트를 하나 더 낼 뿐입니다.

한 줄은 위임 묶음(오케스트레이터 왕복 하나)마다 한 번입니다. 탐색 넷이 함께 돌아도 「정리」 줄은 하나입니다.
"""

from collections.abc import Iterable, Sequence

from heymoa.application.dto.chat_plan import Todo
from heymoa.application.policies.chat import ProgressLines

__all__ = ["ProgressMoments"]


class ProgressMoments:
    def __init__(self, lines: ProgressLines | None = None) -> None:
        """문구가 없으면 아무 줄도 내지 않습니다. 고정 진행 줄을 안 쓰는 조립(시험 등)의 기본값입니다."""
        self._lines = lines
        self._open: set[str] = set()
        self._planning = False
        self._reported = False
        self._answered = True
        """묶음이 열리기 전에는 낼 「답」 줄이 없습니다."""

    def record_delegations(self, call_ids: Iterable[str]) -> None:
        """오케스트레이터가 탐색을 맡겼습니다. 새 묶음이 열립니다."""
        opened = set(call_ids) - self._open
        if opened:
            self._open |= opened
            self._open_batch()

    def reporting_line(self) -> str | None:
        """탐색 agent 가 보고를 쓰기 시작했습니다. 묶음에서 처음이면 「정리」 줄입니다."""
        if self._reported:
            return None
        self._reported = True
        return self._lines.reporting if self._lines else None

    def answering_line_after(self, call_id: str) -> str | None:
        """맡긴 탐색 하나가 돌아왔습니다. 열린 것이 다 돌아왔으면 「답」 줄입니다."""
        if call_id not in self._open:
            return None
        self._open.discard(call_id)
        return None if self._open or self._planning else self._answering_line()

    def answering_line_for_plan(self, plan: Sequence[Todo]) -> str | None:
        """할 일 목록이 바뀌었습니다. 대기가 남으면 묶음이 열리고, 대기가 다 풀리면 「답」 줄입니다."""
        pending = any(todo["status"] == "pending" for todo in plan)
        if pending and not self._planning:
            self._planning = True
            self._open_batch()
            return None
        if pending or not self._planning:
            return None
        self._planning = False
        return None if self._open else self._answering_line()

    def _open_batch(self) -> None:
        self._reported = False
        self._answered = False

    def _answering_line(self) -> str | None:
        if self._answered:
            return None
        self._answered = True
        return self._lines.answering if self._lines else None
