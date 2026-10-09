"""profile 이 고른 보조 블록이 상황에 맞는 것만 싣나."""

from dataclasses import replace

import pytest

from heymoa.application.dto.notes import (
    MeetingStatus,
    NoteSnapshotDto,
    NoteSummaryDto,
    SpokenLineDto,
)
from heymoa.application.policies.chat import ContextSources
from heymoa.application.services.chat.turn_context import TurnScopedContext
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.domain.value_objects.note_state import NoteState
from heymoa.infrastructure.agent.chatbot.context.sources import context_blocks
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.server.schemas.context import NoteContextBody
from tests.doubles.ports import Sources
from tests.factories.chat import NOTE_ID, context, turn, turn_reads
from tests.factories.notes import brief, workspace

POLICIES = load_policies()
POLICY = POLICIES.chat
SPEC: ContextSources = POLICY.sources or pytest.fail("배포 정책에 보조 블록 예산이 없습니다")
LINES = tuple(
    SpokenLineDto(f"{at}번째 말", at * 1000, "지민", speaker_assigned=True) for at in range(20)
)
MEETING = (NoteState(NOTE_ID, "IN_PROGRESS", "DIARIZING"),)
REVIEW = (NoteState(NOTE_ID, "ENDED", "REVIEWABLE"),)


def _snapshot(lines: tuple[SpokenLineDto, ...] = LINES) -> NoteSnapshotDto:
    return NoteSnapshotDto(
        NOTE_ID,
        "출시 회의",
        MeetingStatus.ENDED,
        lines,
        NoteSummaryDto(overview="배포를 금요일로 정했다"),
    )


async def _blocks(states: tuple[NoteState, ...], snapshot: NoteSnapshotDto) -> str:
    chat_turn = turn(note_ids=(NOTE_ID,), note_states=states)
    sources = Sources(note=snapshot, notes=workspace(brief(NOTE_ID)))
    runtime = replace(context(), turn=chat_turn, sources=sources)
    return await context_blocks(POLICY.select_profile(chat_turn), runtime)


async def test_회의_중이면_마지막_발언만_싣는다() -> None:
    blocks = await _blocks(MEETING, _snapshot())

    assert ("19번째 말" in blocks, f"{19 - SPEC.recent_transcript.lines}번째 말" in blocks) == (
        True,
        False,
    )


async def test_긴_발언은_앞부분만_싣는다() -> None:
    """전문은 탐색이 찾습니다. 턴마다 바뀌는 블록이라 길면 매 턴 캐시 밖 토큰이 늡니다."""
    long = (SpokenLineDto("가" * 1000, 0, "지민", speaker_assigned=True),)

    blocks = await _blocks(MEETING, _snapshot(long))

    assert "가" * (SPEC.recent_transcript.line_chars + 1) not in blocks


async def test_검토_가능이면_개요와_이름_없는_화자_수를_싣는다() -> None:
    lines = (
        SpokenLineDto("안녕하세요", 0, "화자 A", speaker_assigned=False),
        SpokenLineDto("네", 1000, "화자 B", speaker_assigned=False),
        SpokenLineDto("시작하죠", 2000, "지민", speaker_assigned=True),
    )

    blocks = await _blocks(REVIEW, _snapshot(lines))

    assert ("배포를 금요일로" in blocks, "이름 없는 화자: 2명" in blocks) == (True, True)


async def test_지정_여부를_모르면_화자_수를_싣지_않는다() -> None:
    """표시 문자열로 세지 않습니다. server 표시 규칙이 바뀌면 조용히 틀립니다."""
    lines = (SpokenLineDto("안녕하세요", 0, "화자 A"),)

    assert "이름 없는 화자" not in await _blocks(REVIEW, _snapshot(lines))


async def test_상태가_없으면_블록이_없다() -> None:
    assert await _blocks((), _snapshot()) == ""


async def test_보조_블록은_지도가_읽은_노트를_다시_당기지_않는다() -> None:
    """같은 턴의 조회 창구가 노트를 한 번만 당깁니다. 블록 때문에 HTTP 가 늘면 첫 글자가 늦습니다."""
    sources = Sources(note=_snapshot(), notes=workspace(brief(NOTE_ID)))
    scoped = TurnScopedContext(sources, turn_reads())
    chat_turn = turn(note_ids=(NOTE_ID,), note_states=MEETING)
    runtime = replace(context(), turn=chat_turn, sources=scoped)

    await scoped.note(NOTE_ID)
    await context_blocks(POLICY.select_profile(chat_turn), runtime)

    assert sources.asked.count(NOTE_ID) == 1


def test_server_가_보낸_화자_지정_여부를_읽는다() -> None:
    body = NoteContextBody.model_validate(
        {
            "noteId": NOTE_ID,
            "transcript": [{"text": "네", "speaker": "화자 A", "speakerAssigned": False}],
        }
    )

    assert body.to_snapshot().lines[0].speaker_assigned is False


async def _row_names(states: tuple[NoteState, ...]) -> set[str]:
    """그 블록이 실제로 내는 줄의 이름(「분석 개요」, 「이름 없는 화자」)입니다."""
    lines = (SpokenLineDto("네", 0, "화자 A", speaker_assigned=False),)
    blocks = await _blocks(states, _snapshot(lines))
    return {
        line.split(":")[0]
        for line in blocks.splitlines()
        if ": " in line and not line.startswith("[")
    }


def _example_rows(guide: str, head: str) -> list[str]:
    """안내 절 예시에서 그 블록을 흉내 낸 줄의 항목 이름입니다(`검토 현황: 분석 개요 "…", 이름 없는 화자 2명`)."""
    rows = [
        line.split(":", 1)[1]
        for line in POLICIES.prompt_fallbacks[guide].splitlines()
        if line.strip().startswith(f"{head}:")
    ]
    return [item.strip().split(" ")[0] for row in rows for item in row.split(",")]


async def test_검토_안내_절_예시는_블록이_내는_줄만_쓴다() -> None:
    """안내 절이 블록에 없는 줄을 약속하면 모델이 그 값을 지어내거나 0 으로 말합니다."""
    names = await _row_names(REVIEW)

    assert all(
        any(name.startswith(item) or item.startswith(name.split(" ")[0]) for name in names)
        for item in _example_rows("chat/guide/review", "검토 현황")
    ), (names, _example_rows("chat/guide/review", "검토 현황"))


class _OneUnreadable(Sources):
    """노트 하나만 못 읽습니다. 나머지는 같은 스냅숏을 돌려줍니다."""

    async def note(self, note_id: str) -> NoteSnapshotDto:
        if note_id == "0NOTEBROKEN01":
            raise ContextUnavailableError(note_id)
        return await super().note(note_id)


async def test_노트_하나를_못_읽어도_다른_회의의_블록은_싣는다() -> None:
    """보조 블록은 덧붙이는 자료입니다. 한 노트의 조회 실패가 턴이나 다른 노트의 블록을 막으면 안 됩니다."""
    states = (NoteState("0NOTEBROKEN01", "IN_PROGRESS", "DIARIZING"), *MEETING)
    chat_turn = turn(note_ids=("0NOTEBROKEN01", NOTE_ID), note_states=states)
    listed = workspace(brief("0NOTEBROKEN01"), brief(NOTE_ID))
    runtime = replace(
        context(), turn=chat_turn, sources=_OneUnreadable(note=_snapshot(), notes=listed)
    )

    blocks = await context_blocks(POLICY.select_profile(chat_turn), runtime)

    assert "19번째 말" in blocks


async def test_발언이_없는_회의는_이름_없는_화자_수를_싣지_않는다() -> None:
    """발언이 없으면 화자를 셀 수 없습니다. 「0명」은 지정이 끝났다는 뜻으로 읽힙니다."""
    assert "이름 없는 화자" not in await _blocks(REVIEW, _snapshot(()))


async def test_워크스페이스에_없는_노트는_보조_블록에_싣지_않는다() -> None:
    """지도와 같은 경계를 지납니다. 상태 필드만 보고 읽으면 다른 워크스페이스 회의의 전사가 모델에 실립니다."""
    chat_turn = turn(note_ids=(NOTE_ID,), note_states=MEETING)
    sources = Sources(note=_snapshot(), notes=workspace(brief("0OTHERNOTE001")))
    runtime = replace(context(), turn=chat_turn, sources=sources)

    assert await context_blocks(POLICY.select_profile(chat_turn), runtime) == ""
