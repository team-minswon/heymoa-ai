from dataclasses import dataclass

__all__ = ["NoteState"]


@dataclass(frozen=True, slots=True)
class NoteState:
    """server 가 턴을 시작할 때 찍은 범위 노트 하나의 상태입니다. 값은 server 계약의 이름을 문자열 그대로 둡니다."""

    note_id: str
    meeting_status: str
    analysis_flow_status: str
