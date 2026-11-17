from dataclasses import dataclass
from datetime import datetime

from heymoa.domain.value_objects.chat.note_state import NoteState
from heymoa.domain.value_objects.language import Language

__all__ = ["ChatTurn"]

MAX_SCOPE_ITEMS = 20
"""한 턴에 붙일 수 있는 회의록·프로젝트 수입니다."""


@dataclass(frozen=True, slots=True)
class ChatTurn:
    """대화의 한 턴과 그 턴의 범위입니다."""

    chat_id: str
    message: str
    workspace_id: str
    note_ids: tuple[str, ...] = ()
    project_ids: tuple[str, ...] = ()
    requested_by: str = ""
    """메시지 입력자의 표시 이름입니다. 도구 실행 기록과 승인 카드에 보입니다."""
    requested_by_user_id: str = ""
    """메시지 입력자의 사용자 id(TSID) 입니다. 비어 있어도 검사하지 않습니다."""
    turn_id: str = ""
    """server 가 이 실행에 붙인 id 입니다. 로그와 trace 를 잇는 데만 쓰고 검사하지 않습니다."""
    note_states: tuple[NoteState, ...] = ()
    """턴 시작 때 찍은 범위 노트의 상태입니다. 비어 있으면 상태를 모르는 것입니다."""
    requested_at: datetime | None = None
    """턴을 시작한 시각입니다. server 가 정한 시간대의 오프셋이 붙어 옵니다."""
    language: Language = Language.KO

    def __post_init__(self) -> None:
        if not self.chat_id:
            raise ValueError("chat_id가 비었습니다")
        if not self.message.strip():
            raise ValueError("빈 메시지로는 턴을 돌릴 수 없습니다")
        if not self.workspace_id:
            raise ValueError("workspace_id가 비었습니다")
        for label, ids in (("note_ids", self.note_ids), ("project_ids", self.project_ids)):
            if len(ids) > MAX_SCOPE_ITEMS:
                raise ValueError(f"{label}가 {MAX_SCOPE_ITEMS}개를 넘었습니다: {len(ids)}")
        if stray := {state.note_id for state in self.note_states} - set(self.note_ids):
            raise ValueError(f"범위 밖 노트의 상태입니다: {len(stray)}개")
        if self.requested_at is not None and self.requested_at.utcoffset() is None:
            raise ValueError("requested_at에 시간대가 없습니다")

    @property
    def scoped(self) -> bool:
        """범위가 붙었는지 판정합니다. 안 붙었으면 워크스페이스 전체가 범위입니다."""
        return bool(self.note_ids or self.project_ids)
