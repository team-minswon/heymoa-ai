"""노트를 모델이 읽는 텍스트로 옮깁니다.

도구도 리트리버도 이것을 씁니다. 어느 한쪽에 두면 같은 노트가 도구로 읽힐 때와
컨텍스트로 실릴 때 다른 모양이 됩니다.
"""

from collections.abc import Sequence
from dataclasses import replace

import pytest
from langchain.tools import ToolRuntime
from langchain_core.messages import ToolMessage

from heymoa.application.dto.notes import (
    MeetingStatus,
    NoteProposals,
    NoteSnapshot,
    NoteSummary,
    SpokenLine,
    WorkspaceNotes,
)
from heymoa.application.interfaces.context import ContextSource
from heymoa.application.interfaces.transcript_search import RetrievedHit
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.application.services.chat_references import ChatReferences
from heymoa.domain.value_objects.search import SearchHit
from heymoa.infrastructure.agent.chatbot.tool_output import normalize_output
from heymoa.infrastructure.rendering import notes, transcripts
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import TRUNCATED, ToolCatalog
from heymoa.infrastructure.tools.notes import build_notes_read
from heymoa.infrastructure.tools.notes import tool_specs as note_specs
from tests.factories.chat import context as turn_context
from tests.factories.notes import SPOKEN, TITLE, brief, snapshot, workspace
from tests.factories.policies import RENDERING, tool_deps

LIMIT = RENDERING.summary_chars
MAX_NOTE_CHARS = RENDERING.note_chars
SPECS = note_specs(RENDERING)
MARKER = notes.SUMMARY_CLIPPED
TAIL = notes.MIN_CLIPPED_TAIL
TRANSCRIPT_HEADER = "## 전사"


def _note(snapshot: NoteSnapshot) -> str:
    """배포와 같은 요약 예산으로 렌더합니다."""
    return notes.note(snapshot, LIMIT)


def _scoped(
    snapshots: Sequence[NoteSnapshot],
    transcript_chars: int = RENDERING.scoped_transcript_chars,
    references: ChatReferences | None = None,
) -> str:
    return notes.scoped(snapshots, references or ChatReferences(), LIMIT, transcript_chars)


def long_summary(decision_chars: int) -> NoteSummary:
    """결정사항만 길게 만든 요약입니다. 자라는 절이 거기라서입니다."""
    return NoteSummary(
        overview="배포 논의", action_items="- 고치기", decisions="가" * decision_chars
    )


def lined_summary(decision_lines: int) -> NoteSummary:
    """행이 여럿인 긴 요약입니다. 결정사항 18개가 늘어난 모양이 이쪽입니다."""
    return NoteSummary(
        overview="배포 논의",
        action_items="- 고치기",
        decisions="\n".join("- 배포가 아직 수동입니다" for _ in range(decision_lines)),
    )


def with_transcript(summary: NoteSummary, lines: int) -> NoteSnapshot:
    """도구 예산을 넘길 만큼 긴 전사를 가진 노트입니다."""
    return NoteSnapshot(
        note_id="0NOTE00000001",
        title=TITLE,
        status=MeetingStatus.ENDED,
        lines=tuple(SpokenLine(f"{SPOKEN} {each}", each) for each in range(lines)),
        summary=summary,
    )


class _OneNote(ContextSource):
    """그 노트 하나만 아는 조회 창구입니다. 두 경로가 같은 스냅샷을 보게 합니다."""

    def __init__(self, note: NoteSnapshot) -> None:
        self._note = note

    async def note(self, note_id: str) -> NoteSnapshot:
        return self._note

    async def workspace_notes(self, workspace_id: str) -> WorkspaceNotes:
        return workspace(brief(self._note.note_id), workspace_id=workspace_id)

    async def read_proposals(self, note_id: str) -> NoteProposals:
        return NoteProposals(note_id)

    async def read_lines(self, note_id: str, *, first: int, last: int) -> tuple[SpokenLine, ...]:
        return ()


def turn_for(note: NoteSnapshot) -> AgentContext:
    return replace(turn_context(note_ids=(note.note_id,)), sources=_OneNote(note))


async def tool_message(note: NoteSnapshot) -> ToolMessage:
    """도구를 실제로 한 번 돌립니다. 워크스페이스 경계까지 그대로 탑니다."""
    context = turn_for(note)
    runtime: ToolRuntime[AgentContext] = ToolRuntime(
        state={},
        context=context,
        config={},
        stream_writer=lambda _: None,
        tool_call_id="c1",
        store=None,
    )
    call = {
        "type": "tool_call",
        "id": "c1",
        "name": "notes_read",
        "args": {"note": context.references.notes.label_of(note.note_id), "runtime": runtime},
    }
    deps = tool_deps()
    message = await build_notes_read(deps, RENDERING).ainvoke(call)
    assert isinstance(message, ToolMessage)
    return message


async def clamped_tool_text(note: NoteSnapshot) -> str:
    """도구 경로가 모델에게 실제로 내놓는 텍스트입니다. 상한은 `normalize`가 겁니다."""
    clamped = normalize_output(ToolCatalog(SPECS), await tool_message(note))
    assert isinstance(clamped, ToolMessage)
    return str(clamped.content)


def summary_block(text: str) -> str:
    """제목 다음부터 전사 헤더 앞까지입니다."""
    return text.split(TRANSCRIPT_HEADER)[0]


def test_자라는_것이_맨_뒤다() -> None:
    """**프롬프트 캐시가 앞에서부터 일치하는 구간만 먹습니다.** 전사가 앞이면 캐시가 안 걸립니다."""
    text = _note(snapshot())

    assert text.index(TITLE) < text.index("배포 논의") < text.index(SPOKEN)


def test_진행_중_회의는_요약이_없다고_적는다() -> None:
    """`analysis`가 `null`인데 아무 말도 안 하면 모델이 "요약이 없다"를 스스로 못 압니다."""
    text = _note(snapshot(status=MeetingStatus.IN_PROGRESS, summarized=False))

    assert notes.NO_SUMMARY in text


def test_진행_중이어도_전사는_싣는다() -> None:
    """회의 중에도 챗봇을 씁니다. 요약이 없다고 근거까지 빼면 답을 못 합니다."""
    assert SPOKEN in _note(snapshot(status=MeetingStatus.IN_PROGRESS, summarized=False))


def test_오늘_크기의_요약은_안_잘린다() -> None:
    """실측 최대(결정사항 1,616자)에 걸리지 않아야 합니다. 상한은 못 넘게 하는 값입니다."""
    assert notes.SUMMARY_CLIPPED not in _note(snapshot(summary=long_summary(1616)))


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
    assert notes._clip(text, limit) == expected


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
    assert 0 < len(notes._clip(text, LIMIT).removesuffix(MARKER)) <= LIMIT


def test_잘린_뒤에도_마지막_행이_온전하다() -> None:
    """행 중간에서 자르면 문장이 반토막 난 채로 모델에게 갑니다."""
    clipped = notes._clip("\n".join("한 줄입니다" for _ in range(LIMIT)), LIMIT)

    assert clipped.removesuffix(notes.SUMMARY_CLIPPED).endswith("한 줄입니다")


def test_결정사항가_짧다고_덜_실리지_않는다() -> None:
    """남은 자리를 두고 행을 통째로 버리면 짧은 결정사항가 오히려 0자로 갑니다."""
    heavy_head = NoteSummary(overview="가" * 3000, action_items="- 고치기", decisions="나" * 3900)

    assert _note(snapshot(summary=heavy_head)).count("나") > notes.MIN_CLIPPED_TAIL


def test_요약이_최악이어도_도구_결과에_전사가_남는다() -> None:
    """요약이 도구 예산을 다 먹으면 전사가 0자로 밀려납니다."""
    catalog = ToolCatalog(SPECS)

    assert SPOKEN in catalog.clamp_result(
        "notes_read", _note(snapshot(summary=long_summary(20000)))
    )


def test_요약이_잘려도_앞_절은_그대로_남는다() -> None:
    """뒤에서 자르니 결정사항가 먼저 없어지고 요약·액션아이템은 살아야 합니다."""
    assert "배포 논의" in _note(snapshot(summary=long_summary(20000)))


def test_개행_없는_결정사항도_잘린_채로_실린다() -> None:
    """행 하나가 통째로 버려지면 예산이 남는데도 결정사항가 0자로 갑니다."""
    text = _note(snapshot(summary=long_summary(20000)))

    assert text.count("가") > LIMIT // 2


def test_요약_상한이_도구_예산의_절반이다() -> None:
    """한쪽 상수만 움직이면 전사 몫이 조용히 사라집니다."""
    assert LIMIT * 2 <= MAX_NOTE_CHARS


def test_잘린_요약_덩어리가_도구_예산을_다_먹지_못한다() -> None:
    """표시 문구까지 더한 최악의 요약이 예산을 넘으면 전사가 0자가 됩니다."""
    assert LIMIT + len(MARKER) < MAX_NOTE_CHARS


def test_요약이_최악이어도_도구_결과에_전사가_3000자_넘게_남는다() -> None:
    """전사가 한 줄만 남는 것으로는 답을 못 만듭니다. 쓸 만큼 남는지를 봅니다."""
    clamped = ToolCatalog(SPECS).clamp_result(
        "notes_read", _note(with_transcript(lined_summary(2000), 2000))
    )

    assert len(clamped[clamped.index("## 전사") :]) > 3000


def test_요약이_없으면_자르기가_관여하지_않는다() -> None:
    text = _note(snapshot(status=MeetingStatus.IN_PROGRESS, summarized=False))

    assert notes.SUMMARY_CLIPPED not in text


def test_잘렸다는_표시가_다시_읽기를_유도하지_않는다() -> None:
    """`note` 프로필에는 도구가 없어서 다시 읽으라고 해도 할 수 있는 것이 없습니다."""
    assert notes.SUMMARY_CLIPPED != TRUNCATED


def test_앞_절이_찬_뒤의_긴_행도_상한을_안_넘는다() -> None:
    """남은 자리로 자르는 계산이 어긋나면 요약이 상한을 넘어 전사 몫을 먹습니다."""
    clipped = notes._clip("## 결정사항\n" + "가" * 20000, LIMIT)

    assert len(clipped.removesuffix(MARKER)) == LIMIT


def test_결정사항가_더_길어져도_요약_덩어리가_같다() -> None:
    """**프리필 접두사가 흔들리면 프롬프트 캐시가 매 턴 새로 듭니다.**"""
    text = _note(snapshot(summary=long_summary(20000)))

    assert summary_block(text) == summary_block(_note(snapshot(summary=long_summary(50000))))


def test_요약이_잘려도_절_순서가_그대로다() -> None:
    """자르는 자리가 뒤가 아니면 전사가 요약 앞으로 올라옵니다."""
    text = _note(snapshot(summary=long_summary(20000)))

    assert text.index(TITLE) < text.index("## 요약") < text.index(TRANSCRIPT_HEADER)


def test_요약이_잘려도_노트가_전사로_끝난다() -> None:
    """표시 문구가 맨 뒤에 붙으면 전사가 잘린 요약의 일부로 읽힙니다."""
    assert _note(snapshot(summary=long_summary(20000))).endswith(SPOKEN)


def test_요약_세_절이_비어_있어도_전사_헤더가_남는다() -> None:
    """빈 문자열 세 개는 요약이 없는 것과 다릅니다. 전사는 그대로 실려야 합니다."""
    assert TRANSCRIPT_HEADER in _note(snapshot(summary=NoteSummary("", "", "")))


def test_요약_세_절이_비어_있으면_잘렸다는_표시가_안_붙는다() -> None:
    assert MARKER not in _note(snapshot(summary=NoteSummary("", "", "")))


def test_전사가_없으면_없다고_적는다() -> None:
    """빈 블록이면 모델이 전사를 못 받은 것인지 회의가 조용했던 것인지 못 가립니다."""
    empty = NoteSnapshot(
        note_id="0NOTE00000001",
        title=TITLE,
        status=MeetingStatus.ENDED,
        lines=(),
        summary=long_summary(20000),
    )

    assert notes.NO_TRANSCRIPT in _note(empty)


async def test_도구와_범위_블록이_같은_요약을_본다() -> None:
    """자르는 자리가 둘로 갈리면 같은 노트가 경로마다 다른 요약으로 실립니다.

    도구는 전사까지 싣고 범위 블록은 요약만 싣지만, **요약을 자르는 자리는 하나**여야 합니다.
    """
    note = with_transcript(long_summary(20000), 5)

    assert _summary_of(_scoped([note])) == _summary_of(str((await tool_message(note)).content))


async def test_범위_블록은_긴_전사를_안_싣고_안_실었다고_적는다() -> None:
    """전사까지 늘 실으면 회의록 수만큼 곱해집니다. 상한을 넘으면 검색으로 닿게 두되,
    그 사실을 블록에 적어 모델이 "전사가 없다" 로 읽지 않게 합니다.
    """
    note = with_transcript(lined_summary(200), 50)

    block = _scoped([note], transcript_chars=10)

    assert (TRANSCRIPT_HEADER in block, notes.TRANSCRIPT_OMITTED in block) == (False, True)


async def test_범위_블록은_상한_안의_전사를_통째로_싣는다() -> None:
    """짧은 회의는 근거가 손에 있는데 안 실어서 모델이 "확인할 수 없다" 고 답하던 자리입니다."""
    block = _scoped([snapshot()])

    assert (TRANSCRIPT_HEADER in block, SPOKEN in block) == (True, True)


def test_끝난_회의에_요약이_없으면_진행_중이라고_하지_않는다() -> None:
    """요약이 없는 이유가 다르면 문장도 달라야 합니다. "진행 중" 은 끝난 회의에서 거짓말입니다."""
    text = _note(snapshot(status=MeetingStatus.ENDED, summarized=False))

    assert (notes.SUMMARY_PENDING in text, notes.NO_SUMMARY in text) == (True, False)


def test_범위_블록에서도_결정사항이_상한을_넘겨_실리지_않는다() -> None:
    """**이 경로에는 `clamp`가 없습니다.** 상한이 렌더에 없으면 결정사항이 통째로 실립니다."""
    small = with_transcript(long_summary(20000), 5)
    huge = with_transcript(long_summary(50000), 5)

    assert _scoped([small]) == _scoped([huge])


def test_범위_블록이_제목_옆에_번호를_단다() -> None:
    """**번호가 없으면 모델이 목록 블록을 제목으로 되짚습니다.**

    동명 회의록이면 그 되짚기가 엉뚱한 것을 집습니다. 표기가 목록 한 줄과 같아야 같은
    노트로 읽힙니다 -- 갈라지면 모델이 둘을 다른 것으로 봅니다. 같은 턴의 표를 쓰면
    두 블록의 번호도 같습니다.
    """
    note = snapshot("0NOTE00000009")
    references = ChatReferences()

    block = _scoped([note], references=references)
    listed = notes.index(workspace(brief("0NOTE00000009")), references)

    assert f"### [N1] {note.title}" in block
    assert f"- [N1] {note.title}" in listed and references.notes.item_at("N1") == note.note_id


def test_목록은_프로젝트에도_번호를_단다() -> None:
    """도구가 프로젝트를 번호로 받으므로 목록 소제목이 그 번호를 줍니다."""
    references = ChatReferences()

    listed = notes.index(workspace(brief()), references)

    assert "## [P1] 결제 개편" in listed and references.projects.item_at("P1") == brief().project_id


def test_범위가_비면_빈_문자열이다() -> None:
    """붙인 것이 없으면 이 절 자체가 없습니다. 빈 제목만 남기면 모델이 범위가 있다고 읽습니다."""
    assert _scoped([]) == ""


def _summary_of(text: str) -> str:
    """요약 덩어리만 떼어냅니다. 두 경로가 같은 자리에서 자르는지 보는 용도입니다."""
    body = text.split("## 요약", 1)[-1]
    return body.split(TRANSCRIPT_HEADER, 1)[0].strip()


def test_목록에_노트_번호가_들어가고_id_는_안_보인다() -> None:
    """**모델이 다음 도구 호출에 쓸 값은 번호입니다.** id 는 옮겨 적다 틀리고 토큰만 씁니다."""
    listed = notes.index(workspace(), ChatReferences())

    assert "[N1]" in listed and "0NOTE00000001" not in listed


def test_목록에_제목이_들어간다() -> None:
    assert TITLE in notes.index(workspace(), ChatReferences())


def test_목록이_요약_유무를_알려준다() -> None:
    """요약이 없는 노트를 읽으라고 하면 도구 왕복 한 번을 헛씁니다."""
    assert "요약 없음" in notes.index(workspace(brief(has_summary=False)), ChatReferences())


def test_노트가_없으면_없다고_적는다() -> None:
    """빈 문자열이면 모델이 조회가 실패한 것으로 읽습니다."""
    empty = WorkspaceNotes(workspace_id="01JWORKSPACE1", notes=())

    assert notes.index(empty, ChatReferences()) == notes.EMPTY_INDEX


def test_검색_결과의_회의록도_목록과_같은_번호를_받는다() -> None:
    """**목록과 검색이 표를 따로 들면 같은 회의록이 두 번호로 실립니다.**

    모델은 그것을 다른 회의록으로 읽고, 도구에 넘긴 번호는 엉뚱한 노트를 엽니다.
    번호가 하나여야 하는 것은 한 턴의 표가 하나이기 때문입니다.
    """
    references = ChatReferences()
    second = "0NOTE00000002"

    listed = notes.index(workspace(brief("0NOTE00000001"), brief(second)), references)
    found = transcripts.hits(
        [
            RetrievedHit(
                SearchHit(second, "배포 얘기", 30_000), frozenset({RetrievalChannel.VECTOR})
            )
        ],
        references,
    )

    assert (f"- [N2] {TITLE}" in listed, found.startswith("- [N2] ")) == (True, True)


def test_전사_줄에_화자_이름을_앞에_붙인다() -> None:
    """「누가 말했나」를 모델이 답하려면 줄마다 사람이 있어야 합니다. 라벨이 없는 줄은 본문만 싣습니다."""
    note = replace(
        snapshot(),
        lines=(SpokenLine("배포는 목요일에 합시다", 0, "김민수"), SpokenLine("네", 1)),
    )

    assert _note(note).endswith("\n김민수: 배포는 목요일에 합시다\n네")


def test_화자_없는_줄이_있으면_발화_속_이름이_말한_사람이_아니라고_알린다() -> None:
    """화자 없는 전사에서 언급된 이름을 담당으로 단정했습니다(speakerless-mentioned-name)."""
    note = replace(snapshot(), lines=(SpokenLine("소라님이 만든 표를 참고했습니다", 0),))

    assert f"{TRANSCRIPT_HEADER}\n(화자를 구분하지 못한 줄이 있습니다." in _note(note)
