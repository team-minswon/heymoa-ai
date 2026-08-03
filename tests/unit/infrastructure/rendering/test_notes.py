"""노트를 모델이 읽는 텍스트로 옮깁니다.

도구도 리트리버도 이것을 씁니다. 어느 한쪽에 두면 같은 노트가 도구로 읽힐 때와
컨텍스트로 실릴 때 다른 모양이 됩니다.
"""

from heymoa.application.dto.notes import MeetingStatus, NoteSummary, WorkspaceNotes
from heymoa.infrastructure.rendering import notes
from heymoa.infrastructure.tools.catalog import TRUNCATED, ToolCatalog
from heymoa.infrastructure.tools.notes import SPECS
from tests.factories.notes import SPOKEN, TITLE, brief, snapshot, workspace

LIMIT = notes.MAX_SUMMARY_CHARS


def long_summary(insight_chars: int) -> NoteSummary:
    """인사이트만 길게 만든 요약입니다. 자라는 절이 거기라서입니다."""
    return NoteSummary(overview="배포 논의", action_items="- 고치기", insights="가" * insight_chars)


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


def test_오늘_크기의_요약은_안_잘린다() -> None:
    """실측 최대(인사이트 1,616자)에 걸리지 않아야 합니다. 상한은 못 넘게 하는 값입니다."""
    assert notes.SUMMARY_CLIPPED not in notes.note(snapshot(summary=long_summary(1616)))


def test_상한과_같으면_안_자른다() -> None:
    assert notes._clip("가" * LIMIT, LIMIT) == "가" * LIMIT


def test_상한을_넘으면_표시_길이까지_포함해_묶인다() -> None:
    text = "\n".join("한 줄입니다" for _ in range(LIMIT))

    assert len(notes._clip(text, LIMIT)) <= LIMIT + len(notes.SUMMARY_CLIPPED)


def test_잘린_뒤에도_마지막_행이_온전하다() -> None:
    """행 중간에서 자르면 문장이 반토막 난 채로 모델에게 갑니다."""
    clipped = notes._clip("\n".join("한 줄입니다" for _ in range(LIMIT)), LIMIT)

    assert clipped.removesuffix(notes.SUMMARY_CLIPPED).endswith("한 줄입니다")


def test_개행_없는_한_행도_상한_안에_들어간다() -> None:
    """행 단위로만 자르면 개행 없는 인사이트에서 요약이 통째로 사라집니다."""
    clipped = notes._clip("가" * 20000, LIMIT)

    assert 0 < len(clipped) <= LIMIT + len(notes.SUMMARY_CLIPPED)


def test_요약이_최악이어도_도구_결과에_전사가_남는다() -> None:
    """요약이 도구 예산을 다 먹으면 전사가 0자로 밀려납니다."""
    catalog = ToolCatalog(SPECS)

    assert SPOKEN in catalog.clamp("notes_read", notes.note(snapshot(summary=long_summary(20000))))


def test_요약이_없으면_자르기가_관여하지_않는다() -> None:
    text = notes.note(snapshot(status=MeetingStatus.IN_PROGRESS, summarized=False))

    assert notes.SUMMARY_CLIPPED not in text


def test_잘렸다는_표시가_다시_읽기를_유도하지_않는다() -> None:
    """`note` 프로필에는 도구가 없어서 다시 읽으라고 해도 할 수 있는 것이 없습니다."""
    assert notes.SUMMARY_CLIPPED != TRUNCATED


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
