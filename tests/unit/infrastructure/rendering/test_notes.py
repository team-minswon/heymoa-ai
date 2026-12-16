"""노트를 모델이 읽는 텍스트로 옮깁니다.

도구도 리트리버도 이것을 씁니다. 어느 한쪽에 두면 같은 노트가 도구로 읽힐 때와
컨텍스트로 실릴 때 다른 모양이 됩니다.
"""

import pytest

from heymoa.application.dto.notes import (
    MeetingStatus,
    NoteSnapshotDto,
    NoteSummaryDto,
    WorkspaceNotesDto,
)
from heymoa.application.interfaces.search.transcript_search import RetrievedHitDto
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.domain.value_objects.search import SearchHitVo
from heymoa.infrastructure.rendering import notes, transcripts
from heymoa.infrastructure.tools.catalog import TRUNCATED
from heymoa.infrastructure.tools.notes import tool_specs as note_specs
from tests.factories.notes import TITLE, brief, snapshot, workspace
from tests.factories.policies import PHRASES, RENDERING

LIMIT = RENDERING.summary_chars
SPECS = note_specs(RENDERING)
MARKER = "\n\n" + PHRASES["chat/notes/summary_clipped"]
TAIL = notes.MIN_CLIPPED_TAIL
TRANSCRIPT_HEADER = "## 전사"


def _note(snapshot: NoteSnapshotDto) -> str:
    """배포와 같은 요약 예산으로 렌더합니다."""
    return notes.saved_summary(snapshot.summary, LIMIT, PHRASES)


def long_summary(decision_chars: int) -> NoteSummaryDto:
    """결정사항만 길게 만든 요약입니다. 자라는 절이 거기라서입니다."""
    return NoteSummaryDto(
        overview="배포 논의", action_items="- 고치기", decisions="가" * decision_chars
    )


def test_진행_중_회의는_요약이_없다고_적는다() -> None:
    """`analysis`가 `null`인데 아무 말도 안 하면 모델이 "요약이 없다"를 스스로 못 압니다."""
    text = notes.scoped_index(
        (snapshot(status=MeetingStatus.IN_PROGRESS, summarized=False),),
        None,
        ChatReferences(),
        RENDERING.index_summary_chars,
        PHRASES,
    )

    assert PHRASES["chat/notes/no_summary"] in text


def test_오늘_크기의_요약은_안_잘린다() -> None:
    """실측 최대(결정사항 1,616자)에 걸리지 않아야 합니다. 상한은 못 넘게 하는 값입니다."""
    assert ("\n\n" + PHRASES["chat/notes/summary_clipped"]) not in _note(
        snapshot(summary=long_summary(1616))
    )


def test_잘린_요약을_전체_내용이라고_알리지_않는다() -> None:
    text = _note(snapshot(summary=NoteSummaryDto(overview="가" * (LIMIT + 1) + "뒤쪽 담당")))

    assert (
        "뒤쪽 담당" in text,
        text.endswith(
            "(요약이 출력 한도에서 잘려 일부만 보입니다. 같은 인자로 다시 읽어도 같은 구간입니다)"
        ),
    ) == (False, True)


_LINES = ["한 줄입니다"] * 100
_KEPT = "\n".join(_LINES[:-1])

_CLIP_EXACT = [
    ("상한과 같으면 안 자른다", "가" * LIMIT, LIMIT, "가" * LIMIT),
    ("상한보다 한 글자 길면 잘린다", "가" * (LIMIT + 1), LIMIT, "가" * LIMIT + MARKER),
    ("빈 요약에는 표시가 안 붙는다", "", LIMIT, ""),
    ("상한이 0이면 한 글자도 안 남는다", "가나다", 0, MARKER),
    ("상한이 1이면 한 글자만 남는다", "가나다", 1, "가" + MARKER),
    (
        "첫 행이 상한과 같으면 그 행이 통째로 남는다",
        "가" * LIMIT + "\n뒤에 더 있습니다",
        LIMIT,
        "가" * LIMIT + MARKER,
    ),
    (
        "남은 자리가 조각을 못 남기면 그 행이 통째로 빠진다",
        "가" * (LIMIT - 3) + "\n" + "나" * 50,
        LIMIT,
        "가" * (LIMIT - 3) + MARKER,
    ),
    (
        "남은 자리가 조각 최소길이와 같으면 그 행을 잘라 남긴다",
        "가" * (LIMIT - TAIL - 1) + "\n" + "나" * 500,
        LIMIT,
        "가" * (LIMIT - TAIL - 1) + "\n" + "나" * TAIL + MARKER,
    ),
    (
        "남은 자리가 조각 최소길이보다 한 글자 모자라면 그 행이 통째로 빠진다",
        "가" * (LIMIT - TAIL) + "\n" + "나" * 500,
        LIMIT,
        "가" * (LIMIT - TAIL) + MARKER,
    ),
    ("마지막 행 자리만 모자라면 그 행만 빠진다", "\n".join(_LINES), len(_KEPT) + 1, _KEPT + MARKER),
]


@pytest.mark.parametrize(
    "text,limit,expected",
    [case[1:] for case in _CLIP_EXACT],
    ids=[case[0] for case in _CLIP_EXACT],
)
def test_자르기가_경계마다_정해진_것만_남긴다(text: str, limit: int, expected: str) -> None:
    """한 칸이 어긋나면 문장이 반토막 나거나 행이 통째로 사라집니다.

    경계마다 함수를 두면 같은 축을 도는 것이 여럿으로 흩어져서, 상한 계산을 고칠 때
    어디까지 다시 봐야 하는지가 안 보입니다.
    """
    assert notes._clip(text, limit, PHRASES) == expected


_CLIP_BOUNDED = [
    ("행이 여럿인 요약", "\n".join("한 줄입니다" for _ in range(LIMIT))),
    ("개행 없는 한 행", "가" * 20000),
    ("개행뿐인 요약", "\n" * (LIMIT * 2)),
    ("행 구분자가 CRLF", "\r\n".join("한 줄입니다" for _ in range(LIMIT))),
]


@pytest.mark.parametrize(
    "text", [case[1] for case in _CLIP_BOUNDED], ids=[case[0] for case in _CLIP_BOUNDED]
)
def test_어떤_모양이든_상한을_안_넘고_통째로_사라지지도_않는다(text: str) -> None:
    """상한을 넘으면 전사 몫을 먹고, 0자로 가면 요약이 통째로 사라집니다."""
    assert 0 < len(notes._clip(text, LIMIT, PHRASES).removesuffix(MARKER)) <= LIMIT


def test_잘린_뒤에도_마지막_행이_온전하다() -> None:
    """행 중간에서 자르면 문장이 반토막 난 채로 모델에게 갑니다."""
    clipped = notes._clip("\n".join("한 줄입니다" for _ in range(LIMIT)), LIMIT, PHRASES)

    assert clipped.removesuffix("\n\n" + PHRASES["chat/notes/summary_clipped"]).endswith(
        "한 줄입니다"
    )


def test_결정사항가_짧다고_덜_실리지_않는다() -> None:
    """남은 자리를 두고 행을 통째로 버리면 짧은 결정사항가 오히려 0자로 갑니다."""
    heavy_head = NoteSummaryDto(
        overview="가" * 3000, action_items="- 고치기", decisions="나" * 3900
    )

    assert _note(snapshot(summary=heavy_head)).count("나") > notes.MIN_CLIPPED_TAIL


def test_요약이_잘려도_앞_절은_그대로_남는다() -> None:
    """뒤에서 자르니 결정사항가 먼저 없어지고 요약·액션아이템은 살아야 합니다."""
    assert "배포 논의" in _note(snapshot(summary=long_summary(20000)))


def test_개행_없는_결정사항도_잘린_채로_실린다() -> None:
    """행 하나가 통째로 버려지면 예산이 남는데도 결정사항가 0자로 갑니다."""
    text = _note(snapshot(summary=long_summary(20000)))

    assert text.count("가") > LIMIT // 2


def test_요약이_없으면_자르기가_관여하지_않는다() -> None:
    text = _note(snapshot(status=MeetingStatus.IN_PROGRESS, summarized=False))

    assert ("\n\n" + PHRASES["chat/notes/summary_clipped"]) not in text


def test_잘렸다는_표시가_다시_읽기를_유도하지_않는다() -> None:
    """`note` 프로필에는 도구가 없어서 다시 읽으라고 해도 할 수 있는 것이 없습니다."""
    assert ("\n\n" + PHRASES["chat/notes/summary_clipped"]) != TRUNCATED


def test_앞_절이_찬_뒤의_긴_행도_상한을_안_넘는다() -> None:
    """남은 자리로 자르는 계산이 어긋나면 요약이 상한을 넘어 전사 몫을 먹습니다."""
    clipped = notes._clip("## 결정사항\n" + "가" * 20000, LIMIT, PHRASES)

    assert len(clipped.removesuffix(MARKER)) == LIMIT


def test_결정사항가_더_길어져도_요약_덩어리가_같다() -> None:
    """**프리필 접두사가 흔들리면 프롬프트 캐시가 매 턴 새로 듭니다.**"""
    text = _note(snapshot(summary=long_summary(20000)))

    assert text == _note(snapshot(summary=long_summary(50000)))


def test_요약이_잘려도_절_순서가_그대로다() -> None:
    """자르는 자리가 뒤여야 앞 절이 남습니다."""
    text = _note(snapshot(summary=long_summary(20000)))

    assert text.index("## 요약") < text.index("## 액션아이템") < text.index("## 결정사항")


def test_요약_세_절이_비어_있으면_잘렸다는_표시가_안_붙는다() -> None:
    assert MARKER not in _note(snapshot(summary=NoteSummaryDto("", "", "")))


def test_끝난_회의에_요약이_없으면_진행_중이라고_하지_않는다() -> None:
    """요약이 없는 이유가 다르면 문장도 달라야 합니다. "진행 중" 은 끝난 회의에서 거짓말입니다."""
    text = notes.scoped_index(
        (snapshot(status=MeetingStatus.ENDED, summarized=False),),
        None,
        ChatReferences(),
        RENDERING.index_summary_chars,
        PHRASES,
    )

    assert (
        PHRASES["chat/notes/summary_pending"] in text,
        PHRASES["chat/notes/no_summary"] in text,
    ) == (True, False)


def test_목록은_프로젝트에도_번호를_단다() -> None:
    """도구가 프로젝트를 번호로 받으므로 목록 소제목이 그 번호를 줍니다."""
    references = ChatReferences()

    listed = notes.index(workspace(brief()), references, PHRASES)

    assert "## [P1] 결제 개편" in listed and references.projects.item_at("P1") == brief().project_id


def test_범위가_비면_빈_문자열이다() -> None:
    """붙인 것이 없으면 이 절 자체가 없습니다. 빈 제목만 남기면 모델이 범위가 있다고 읽습니다."""
    assert (
        notes.scoped_index([], None, ChatReferences(), RENDERING.index_summary_chars, PHRASES) == ""
    )


def test_목록에_노트_번호가_들어가고_id_는_안_보인다() -> None:
    """**모델이 다음 도구 호출에 쓸 값은 번호입니다.** id 는 옮겨 적다 틀리고 토큰만 씁니다."""
    listed = notes.index(workspace(), ChatReferences(), PHRASES)

    assert "[N1]" in listed and "0NOTE00000001" not in listed


def test_목록에_제목이_들어간다() -> None:
    assert TITLE in notes.index(workspace(), ChatReferences(), PHRASES)


def test_목록이_요약_유무를_알려준다() -> None:
    """요약이 없는 노트를 읽으라고 하면 도구 왕복 한 번을 헛씁니다."""
    assert "요약 없음" in notes.index(
        workspace(brief(has_summary=False)), ChatReferences(), PHRASES
    )


def test_노트가_없으면_없다고_적는다() -> None:
    """빈 문자열이면 모델이 조회가 실패한 것으로 읽습니다."""
    empty = WorkspaceNotesDto(workspace_id="01JWORKSPACE1", notes=())

    assert notes.index(empty, ChatReferences(), PHRASES) == (
        PHRASES["chat/notes/index_title"] + "\n\n" + PHRASES["chat/notes/index_empty"]
    )


def test_검색_결과의_회의록도_목록과_같은_번호를_받는다() -> None:
    """**목록과 검색이 표를 따로 들면 같은 회의록이 두 번호로 실립니다.**

    모델은 그것을 다른 회의록으로 읽고, 도구에 넘긴 번호는 엉뚱한 노트를 엽니다.
    번호가 하나여야 하는 것은 한 턴의 표가 하나이기 때문입니다.
    """
    references = ChatReferences()
    second = "0NOTE00000002"

    listed = notes.index(workspace(brief("0NOTE00000001"), brief(second)), references, PHRASES)
    found = transcripts.hits(
        [
            RetrievedHitDto(
                SearchHitVo(second, "배포 얘기", 30_000), frozenset({RetrievalChannel.VECTOR})
            )
        ],
        references,
    )

    assert (f"- [N2] {TITLE}" in listed, found.startswith("- [N2] ")) == (True, True)


def test_한국어_범위_색인은_문구를_옮기기_전과_같은_글이다() -> None:
    """문구를 `phrases/ko.yml` 로 옮겨도 모델 입력이 한 바이트도 바뀌지 않아야 합니다."""
    text = notes.scoped_index(
        (snapshot(status=MeetingStatus.ENDED, summarized=False),),
        workspace(brief()),
        ChatReferences(),
        50,
        PHRASES,
        ["0NOTE00000009"],
    )
    assert text == (
        "# 이 질문의 범위\n(색인입니다. 요약은 첫머리만 실었고 전사는 싣지 않았습니다. 분석 전문은 "
        "meeting_summary 로 읽고, 발언은 transcripts_search 에 notes 로 그 회의를 주어 찾습니다)\n\n"
        "### [N1] 7월 3주차 스프린트 회의 (2026-07-22, ENDED)\n이 회의는 끝났지만 요약이 아직 없습니다."
        "\n\n### [N2] (지금은 이 회의록을 읽지 못했습니다)"
    )


def test_한국어_목록은_문구를_옮기기_전과_같은_글이다() -> None:
    assert notes.index(workspace(brief()), ChatReferences(), PHRASES) == (
        "# 워크스페이스 노트 목록\n\n## [P1] 결제 개편\n"
        "- [N1] 7월 3주차 스프린트 회의 (2026-07-22, ENDED, 요약 있음)"
    )
