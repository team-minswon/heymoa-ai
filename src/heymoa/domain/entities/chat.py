from dataclasses import dataclass
from datetime import datetime

__all__ = ["ChatTurn", "NoteState"]

MAX_SCOPE_ITEMS = 20
"""한 턴에 붙일 수 있는 회의록·프로젝트 수입니다.

노트마다 내부 조회를 한 번씩 하고 그 요약이 컨텍스트 예산을 먹습니다. server 도 같은 값으로
막지만 여기서도 봅니다 — 경계 검사를 남에게 맡기지 않습니다.

**근거 있는 숫자가 아닙니다.** "3시간 회의 요약이 몇 자인가"를 재고 다시 정해야 합니다.
"""


@dataclass(frozen=True, slots=True)
class NoteState:
    """server 가 턴을 시작할 때 찍은 범위 노트 하나의 상태입니다.

    값은 server 계약의 이름 그대로 문자열로 둡니다. server 가 값을 더해도 턴이 깨지지 않게
    여기서 목록으로 묶지 않고, 판정은 쓰는 쪽이 아는 값만 봅니다.
    """

    note_id: str
    meeting_status: str
    analysis_flow_status: str


@dataclass(frozen=True, slots=True)
class ChatTurn:
    """한 턴. **범위가 대화가 아니라 여기 있습니다.**

    회의록에 들어가도 대화가 안 갈리고, 대화 도중에 범위를 바꿔도 계약이 안 깨집니다.
    범위는 경계가 아니라 힌트입니다 — 먼저 볼 곳이고, 넓힌 것은 근거 줄에 서서 드러납니다.
    """

    chat_id: str
    message: str
    workspace_id: str
    note_ids: tuple[str, ...] = ()
    project_ids: tuple[str, ...] = ()
    requested_by: str = ""
    """메시지 입력자의 표시 이름입니다. 도구 실행 기록과 승인 카드에 보입니다."""
    requested_by_user_id: str = ""
    """메시지 입력자의 사용자 id(TSID) 입니다. 승인 지식 조회의 조회 주체라 서버가 멤버를 확인합니다.

    **검사하지 않습니다.** 비면 지식 조회만 `INVALID_REQUEST` 로 끝나고 턴은 삽니다 — 서버가
    이 값을 싣기 전(APP-568)의 요청과 eval 경로가 그렇습니다.
    """
    turn_id: str = ""
    """server 가 이 실행에 붙인 id 입니다. **검사하지 않습니다.**

    우리가 돌리는 데 필요한 값이 아니라 로그와 trace 를 server 쪽 턴 행에 잇는 열쇠입니다.
    eval 이 server 없이 부르는 경로가 있어서 비어 있는 것이 정상입니다.
    """
    note_states: tuple[NoteState, ...] = ()
    """턴 시작 때 찍은 범위 노트의 상태입니다. 승인 재개도 같은 값을 받습니다.

    비면 상태를 모르는 것이고, profile 은 범위만으로 고릅니다. 옛 server 와 eval 이 그렇습니다.
    """
    requested_at: datetime | None = None
    """턴을 시작한 시각입니다. server 가 정한 시간대의 오프셋을 달고 와서 그대로 보여 줍니다."""

    def __post_init__(self) -> None:
        if not self.chat_id:
            raise ValueError("chat_id가 비었습니다")
        if not self.message.strip():
            raise ValueError("빈 메시지로는 턴을 돌릴 수 없습니다")
        if not self.workspace_id:
            raise ValueError("workspace_id가 비었습니다")
        # 빈 범위는 정상입니다 -- 워크스페이스 전체가 범위라는 뜻입니다.
        for label, ids in (("note_ids", self.note_ids), ("project_ids", self.project_ids)):
            if len(ids) > MAX_SCOPE_ITEMS:
                raise ValueError(f"{label}가 {MAX_SCOPE_ITEMS}개를 넘었습니다: {len(ids)}")
        if stray := {state.note_id for state in self.note_states} - set(self.note_ids):
            raise ValueError(f"범위 밖 노트의 상태입니다: {len(stray)}개")
        if self.requested_at is not None and self.requested_at.utcoffset() is None:
            raise ValueError("requested_at에 시간대가 없습니다")

    @property
    def scoped(self) -> bool:
        """범위가 붙었나. 안 붙었으면 워크스페이스 전체다."""
        return bool(self.note_ids or self.project_ids)
