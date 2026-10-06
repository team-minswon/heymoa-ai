"""그래프 하나에서 턴마다 profile 을 고르나.

profile 마다 그래프를 두면 승인 카드와 재개 사이에 profile 이 바뀔 때 대기 중인 interrupt 가 다른
그래프의 노드에 남습니다. 그래프가 하나면 그 어긋남이 생길 자리가 없습니다.
"""

from dataclasses import replace

from langchain_core.messages import AIMessage

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.domain.value_objects.note_state import NoteState
from tests.doubles.chat_models import ScriptedModel
from tests.factories.chat import turn
from tests.unit.infrastructure.agent.chatbot.test_explorers import NOTE, POLICIES, _runner

MEETING = (NoteState(NOTE, "IN_PROGRESS", "DIARIZING"),)


def _meeting_on(prompt: str) -> object:
    """회의 중 profile 만 다른 지시문(곧 다른 대본 모델)을 쓰게 한 정책입니다."""
    profiles = dict(POLICIES.chat.profiles)
    orchestrator = profiles["meeting"].orchestrator.model_copy(update={"prompt": prompt})
    profiles["meeting"] = profiles["meeting"].model_copy(update={"orchestrator": orchestrator})
    chat = POLICIES.chat.model_copy(update={"profiles": profiles})
    return replace(POLICIES, chat=chat)


async def _ask(runner: object, states: tuple[NoteState, ...] = ()) -> None:
    chat_turn = turn(message="지금 뭐라고 했어요?", note_ids=(NOTE,), note_states=states)
    async with runner.session(chat_turn, ToolCredentialsDto({})) as session:  # type: ignore[attr-defined]
        [event async for event in session.stream()]


async def test_profile_이_달라도_같은_그래프를_쓴다() -> None:
    runner = _runner({"chat/note": ScriptedModel(replies=[AIMessage("답")] * 2)})
    note = POLICIES.chat.select_profile(turn(note_ids=(NOTE,)))
    meeting = POLICIES.chat.select_profile(turn(note_ids=(NOTE,), note_states=MEETING))

    assert runner._graph(note) is runner._graph(meeting)  # noqa: SLF001 — 그래프 수가 이 테스트의 주제입니다


async def test_턴마다_그_profile_의_모델로_답한다() -> None:
    note, meeting = (
        ScriptedModel(replies=[AIMessage("노트 답")]),
        ScriptedModel(replies=[AIMessage("회의 중 답")]),
    )
    runner = _runner(
        {"chat/note": note, "chat/project": meeting}, policies=_meeting_on("chat/project")
    )

    await _ask(runner)
    await _ask(runner, MEETING)

    assert (note.calls, meeting.calls) == (1, 1)


async def test_profile_이_바뀐_다음_턴도_같은_대화를_잇는다() -> None:
    """같은 checkpoint 를 같은 그래프가 읽습니다. 지난 턴의 질문이 이력에 남아 있어야 합니다."""
    note, meeting = (
        ScriptedModel(replies=[AIMessage("노트 답")]),
        ScriptedModel(replies=[AIMessage("회의 중 답")]),
    )
    runner = _runner(
        {"chat/note": note, "chat/project": meeting}, policies=_meeting_on("chat/project")
    )

    await _ask(runner)
    await _ask(runner, MEETING)

    assert "노트 답" in str(meeting.prompts[0])
