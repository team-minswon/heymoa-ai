"""노트를 모델이 읽는 텍스트로 옮깁니다.

도구도 리트리버도 이것을 씁니다. 어느 한쪽에 두면 같은 노트가 도구로 읽힐 때와
컨텍스트로 실릴 때 다른 모양이 됩니다.
"""

from heymoa.application.dto.notes import MeetingStatus, WorkspaceNotes
from heymoa.infrastructure.rendering import notes
from tests.factories.notes import SPOKEN, TITLE, brief, snapshot, workspace


def test_전사가_들어간다() -> None:
    assert SPOKEN in notes.note(snapshot())


def test_요약이_들어간다() -> None:
    assert "배포 논의" in notes.note(snapshot())


def test_자라는_것이_맨_뒤다() -> None:
    """**프롬프트 캐시가 앞에서부터 일치하는 구간만 먹습니다.** 전사가 앞이면 캐시가 안 걸립니다."""
    text = notes.note(snapshot())

    assert text.index(TITLE) < text.index("배포 논의") < text.index(SPOKEN)


def test_진행_중_회의는_요약이_없다고_적는다() -> None:
    """`analysis`가 `null`인데 아무 말도 안 하면 모델이 "요약이 없다"를 스스로 못 압니다."""
    text = notes.note(snapshot(status=MeetingStatus.IN_PROGRESS, summarized=False))

    assert notes.NO_SUMMARY in text


def test_진행_중이어도_전사는_싣는다() -> None:
    """회의 중에도 챗봇을 씁니다. 요약이 없다고 근거까지 빼면 답을 못 합니다."""
    assert SPOKEN in notes.note(snapshot(status=MeetingStatus.IN_PROGRESS, summarized=False))


def test_목록에_노트_id가_들어간다() -> None:
    """**모델이 다음 도구 호출에 쓸 값입니다.** 없으면 제목으로 지어냅니다."""
    assert "0NOTE00000001" in notes.index(workspace())


def test_목록에_제목이_들어간다() -> None:
    assert TITLE in notes.index(workspace())


def test_목록이_요약_유무를_알려준다() -> None:
    """요약이 없는 노트를 읽으라고 하면 도구 왕복 한 번을 헛씁니다."""
    assert "요약 없음" in notes.index(workspace(brief(has_summary=False)))


def test_노트가_없으면_없다고_적는다() -> None:
    """빈 문자열이면 모델이 조회가 실패한 것으로 읽습니다."""
    empty = WorkspaceNotes(workspace_id="01JWORKSPACE1", notes=())

    assert notes.index(empty) == notes.EMPTY_INDEX
