"""그래프 하나에서 턴마다 profile 을 고르나.

profile 마다 그래프를 두면 승인 카드와 재개 사이에 profile 이 바뀔 때 대기 중인 interrupt 가 다른
그래프의 노드에 남습니다. 그래프가 하나면 그 어긋남이 생길 자리가 없습니다.
"""

from dataclasses import replace

import httpx
from langchain_core.messages import AIMessage

from heymoa.application.dto.credentials import ToolCredentialsDto
from heymoa.application.dto.turn_events import TurnFailed, TurnFinished
from heymoa.application.policies.chat_scope import SCOPES, Scope
from heymoa.domain.value_objects.chat.approval import ApprovalDecision
from heymoa.domain.value_objects.chat.note_state import NoteState
from tests.doubles.chat_models import ScriptedModel
from tests.factories.chat import turn
from tests.factories.policies import transport
from tests.unit.infrastructure.agent.chatbot.test_explorers import (
    NOTE,
    POLICIES,
    QUESTION,
    _call,
    _created,
    _runner,
)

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
    runner = _runner({"chat/base": ScriptedModel(replies=[AIMessage("답")] * 2)})
    note = POLICIES.chat.select_profile(turn(note_ids=(NOTE,)))
    meeting = POLICIES.chat.select_profile(turn(note_ids=(NOTE,), note_states=MEETING))

    assert runner._graph(note) is runner._graph(meeting)  # noqa: SLF001 — 그래프 수가 이 테스트의 주제입니다


async def test_턴마다_그_profile_의_모델로_답한다() -> None:
    note, meeting = (
        ScriptedModel(replies=[AIMessage("노트 답")]),
        ScriptedModel(replies=[AIMessage("회의 중 답")]),
    )
    runner = _runner(
        {"chat/base": note, "chat/scoped": meeting}, policies=_meeting_on("chat/scoped")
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
        {"chat/base": note, "chat/scoped": meeting}, policies=_meeting_on("chat/scoped")
    )

    await _ask(runner)
    await _ask(runner, MEETING)

    assert "노트 답" in str(meeting.prompts[0])


REVIEW = (NoteState(NOTE, "ENDED", "REVIEWABLE"),)


async def test_승인을_기다리는_사이_상태가_바뀌어도_재개가_이어진다() -> None:
    """회의 중에 낸 승인 카드를, 회의가 끝나 검토 가능해진 뒤 승인해도 같은 그래프에서 재개합니다.

    server 는 재개 때 턴 시작 때 찍은 상태를 다시 보내지만, 그 약속이 깨져도 재개가 실패하면 안 됩니다.
    """
    handoff = _call("handoff_linear", {"intent": "issues", "task": "이슈를 만들어 주세요"}, "o1")
    orchestrator = ScriptedModel(
        replies=[
            AIMessage("이슈를 만들게요.", tool_calls=[handoff]),
            AIMessage("이슈를 만들었습니다."),
        ]
    )
    provider = ScriptedModel(
        replies=[
            AIMessage(
                "",
                tool_calls=[
                    _call("linear_create_issue", {"team_id": "T1", "title": "제출일"}, "p1")
                ],
            ),
            AIMessage("APP-1 을 만들었습니다."),
        ]
    )
    runner = _runner(
        {"chat/base": orchestrator, "providers/linear": provider},
        external=transport(httpx.MockTransport(_created)),
        external_writes=True,
    )
    credentials = ToolCredentialsDto({"linear": "linear-token"})
    asked = turn(message=QUESTION, note_ids=(NOTE,), note_states=MEETING)
    resumed = turn(message=QUESTION, note_ids=(NOTE,), note_states=REVIEW)

    async with runner.session(asked, credentials) as session:
        [event async for event in session.stream()]
    pending = await runner.pending_approval(resumed)
    async with runner.session(resumed, credentials) as session:
        events = [event async for event in session.stream(resume=ApprovalDecision.APPROVED)]

    assert (
        pending is not None,
        any(isinstance(event, TurnFailed) for event in events),
        any(isinstance(event, TurnFinished) for event in events),
        provider.calls,
    ) == (True, False, True, 2)


def _turn_in(scope: Scope) -> object:
    """그 네 축으로 골라지는 턴입니다. 회의 중·검토 가능은 같은 노트 하나의 상태로 냅니다."""
    meeting = "IN_PROGRESS" if scope.meeting else "ENDED"
    flow = "REVIEWABLE" if scope.reviewable else "ANALYZING"
    states = (NoteState(NOTE, meeting, flow),) if scope.notes else ()
    return turn(
        note_ids=(NOTE,) if scope.notes else (),
        project_ids=("0PROJ00000001",) if scope.projects else (),
        note_states=states,
    )


def test_어느_범위에서_골라도_그래프를_짓는_재료가_같다() -> None:
    """그래프는 기동 뒤 첫 턴의 profile 로 한 번 짓습니다. 도구·위임·예산이 profile 마다 다르면 첫 턴이
    무엇이었느냐에 따라 다른 그래프가 굳습니다. 턴마다 갈리는 것은 지시문과 모델(`spec`)뿐이어야 합니다."""
    built = [
        POLICIES.chat.select_profile(_turn_in(scope)).model_dump(exclude={"key", "spec"})  # type: ignore[arg-type]
        for scope in SCOPES
    ]

    assert all(each == built[0] for each in built)
