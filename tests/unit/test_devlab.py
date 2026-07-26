"""devlab 목데이터의 두 가지만 봅니다: 합친 워크스페이스가 성립하는가, 전사가 시간대로 열리는가.

devlab은 로컬 전용 도구라 넓게 덮지 않습니다. 다만 이 둘이 깨지면 화면이 조용히 거짓말을
하므로(없는 노트를 목록에 넣거나, 진행 중인 회의가 전사를 통째로 흘림) 여기서 막습니다.
"""

from devlab.dataset import LIVE_NOTE_ID, Meeting, Workspace


def test_워크스페이스는_노트_id가_유일하고_전사가_비지_않는다() -> None:
    ws = Workspace()
    ids = [note["noteId"] for note in ws.notes_list()]

    assert len(ids) == len(set(ids))
    assert LIVE_NOTE_ID in ids
    assert all(note.transcript for note in ws.notes.values())


def test_진행_중인_회의는_경과한_만큼만_공개한다() -> None:
    """읽는 시점에 계산합니다. 실제로 기다리지 않고 `_banked`를 직접 밀어 확인합니다."""
    meeting = Meeting(speed_s=3.0)
    lines = [f"{i}번째 발화" for i in range(10)]

    assert meeting.revealed(lines) == []

    meeting._banked = 9.5
    assert meeting.revealed(lines) == lines[:3]

    meeting.end()
    assert meeting.revealed(lines) == lines


def test_회의가_끝나면_상태가_ENDED다() -> None:
    """`meetingStatus`가 프롬프트 조립을 갈라서, 여기가 틀리면 답의 말투부터 달라집니다."""
    ws = Workspace()
    live = ws.live_note()

    assert ws.meeting_status(live) == "IN_PROGRESS"
    assert ws.transcript(live) == []

    ws.meeting.end()

    assert ws.meeting_status(live) == "ENDED"
    assert ws.transcript(live) == live.transcript


def test_다른_노트는_시계와_무관하게_전문을_준다() -> None:
    ws = Workspace()
    other = next(note for note in ws.notes.values() if not note.live)

    context = ws.note_context(other.id)

    assert context is not None
    assert context["meetingStatus"] == "ENDED"
    assert len(context["transcript"]) == len(other.transcript)
    assert ws.note_context("없는노트") is None
