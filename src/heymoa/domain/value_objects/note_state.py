from dataclasses import dataclass

__all__ = ["NoteState"]


@dataclass(frozen=True, slots=True)
class NoteState:
    """server 가 턴을 시작할 때 찍은 범위 노트 하나의 상태입니다.

    값은 server 계약의 이름 그대로 문자열로 둡니다. server 가 값을 더해도 턴이 깨지지 않게
    여기서 목록으로 묶지 않고, 판정은 쓰는 쪽이 아는 값만 봅니다.
    """

    note_id: str
    meeting_status: str
    analysis_flow_status: str
