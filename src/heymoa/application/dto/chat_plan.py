"""오케스트레이터가 세운 할 일 목록입니다. 그래프 상태(checkpoint)에 그대로 실려 dict 모양입니다."""

from typing import Literal, NotRequired, TypedDict

__all__ = ["Todo", "TodoResult", "TodoStatus"]

type TodoStatus = Literal["pending", "done", "failed", "blocked"]
"""pending 은 아직 안 돈 것, done 은 발견이 붙은 것, failed 는 보고 없이 끝난 것, blocked 는 영영 못 도는 것입니다."""


class Todo(TypedDict):
    id: str
    goal: str
    """탐색 agent 에게 주는 목표입니다. 회의 번호를 써도 됩니다."""
    headline: NotRequired[str]
    """사용자 화면에 서는 한 줄입니다(APP-848). 칸이 생기기 전 대화의 할 일에는 없습니다."""
    worker: str
    """맡을 탐색 agent 이름입니다(`meetings`·`knowledge`)."""
    notes: list[str]
    """좁힐 회의록 번호입니다. 비면 범위를 좁히지 않습니다."""
    depends_on: list[str]
    status: TodoStatus
    finding: str
    """탐색이 보고한 발견 줄입니다. 원 도구 결과는 싣지 않습니다."""
    outcome: NotRequired[str]
    """탐색이 사용자에게 적은 결론 한 줄입니다. 끝난 할 일의 진행 줄에 붙습니다(APP-848)."""


class TodoResult(TypedDict):
    """탐색 하나가 끝나며 할 일에 붙이는 것입니다."""

    id: str
    status: TodoStatus
    finding: str
    outcome: NotRequired[str]
