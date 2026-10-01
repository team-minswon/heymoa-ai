"""오케스트레이터가 할 일 목록을 세우면 코드가 의존 순서대로 탐색에 나눠 보내고, 발견이 계획 절에 붙나.

배포 정책과 지시문으로 그래프를 세우고 모델만 대본으로 바꿉니다.
"""

from dataclasses import replace
from typing import Any

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from heymoa.application.dto.turn_events import ThinkingDelta, ToolStarted, TurnFinished
from heymoa.infrastructure.agent.chatbot.branches.plan import NO_MORE_REPLANS, TOO_MANY
from tests.doubles.chat_models import ScriptedModel
from tests.factories.chat import turn
from tests.unit.infrastructure.agent.chatbot.test_explorers import (
    NOTE,
    POLICIES,
    SAID,
    _call,
    _report,
    _runner,
    _turn,
)
from tests.unit.infrastructure.agent.chatbot.test_explorers import _explorer as _searching

ANSWER = "세 회의에서 건우 님 일을 모았습니다[N1]."


def _todo(id: str, goal: str, *after: str, status: str = "pending") -> dict[str, Any]:
    return {
        "id": id,
        "goal": goal,
        "worker": "meetings",
        "notes": ["N1"],
        "depends_on": list(after),
        "status": status,
    }


def _plan(*todos: dict[str, Any], call_id: str = "p1") -> AIMessage:
    return AIMessage(
        "할 일을 나눠 찾겠습니다.",
        tool_calls=[_call("plan_write", {"todos": list(todos)}, call_id)],
    )


def _orchestrator(*plans: AIMessage) -> ScriptedModel:
    return ScriptedModel(replies=[*plans, AIMessage(ANSWER)])


def _explorer(count: int = 4) -> ScriptedModel:
    return ScriptedModel(replies=[_report(call_id=f"r{at}") for at in range(count)])


def _models(orchestrator: ScriptedModel, explorer: ScriptedModel) -> dict[str, ScriptedModel]:
    return {"chat/note": orchestrator, "explorers/meetings": explorer}


def _goals(explorer: ScriptedModel) -> list[str]:
    """탐색이 처음 읽은 글마다 그 할 일의 목표입니다."""
    briefs = [
        str(prompt[-1].content)
        for prompt in explorer.prompts
        if isinstance(prompt[-1], HumanMessage)
    ]
    return [brief.split("## 찾을 것\n")[1].split("\n")[0] for brief in briefs]


def _plan_section(model: ScriptedModel, at: int) -> str:
    return "".join(str(m.content) for m in model.prompts[at] if 'name="plan"' in str(m.content))


def _limited(**limits: int) -> Any:
    plan = POLICIES.chat.plan.model_copy(update=limits)
    return replace(POLICIES, chat=POLICIES.chat.model_copy(update={"plan": plan}))


async def test_서로_기다리지_않는_할_일은_함께_돌고_발견이_계획_절에_붙는다() -> None:
    orchestrator, explorer = (
        _orchestrator(_plan(_todo("t1", "건우 님 일"), _todo("t2", "지민 님 일"))),
        _explorer(),
    )
    await _turn(_runner(_models(orchestrator, explorer)))

    section = _plan_section(orchestrator, 1)
    assert (
        sorted(_goals(explorer)),
        section.count("앱 스토어 제출은 11월 17일입니다"),
        orchestrator.calls,
    ) == (
        ["건우 님 일", "지민 님 일"],
        2,
        2,
    )


async def test_뒤_할_일은_앞_할_일이_끝난_뒤에_돈다() -> None:
    explorer = _explorer()
    plan = _plan(_todo("t2", "뒤 일", "t1"), _todo("t1", "앞 일"))
    await _turn(_runner(_models(_orchestrator(plan), explorer)))

    assert _goals(explorer) == ["앞 일", "뒤 일"]


async def test_다시_계획하면_끝난_할_일은_다시_돌지_않는다() -> None:
    explorer = _explorer()
    first = _plan(_todo("t1", "앞 일"))
    again = _plan(_todo("t1", "앞 일", status="done"), _todo("t2", "더 찾을 일"), call_id="p2")
    await _turn(_runner(_models(_orchestrator(first, again), explorer)))

    assert _goals(explorer) == ["앞 일", "더 찾을 일"]


async def test_다_끝나면_오케스트레이터가_종합해_답한다() -> None:
    events = await _turn(
        _runner(_models(_orchestrator(_plan(_todo("t1", "건우 님 일"))), _explorer()))
    )

    finished = next(event for event in events if isinstance(event, TurnFinished))
    assert finished.content.endswith("세 회의에서 건우 님 일을 모았습니다.")


async def test_할_일이_상한을_넘으면_실행하지_않고_안내한다() -> None:
    orchestrator, explorer = (
        _orchestrator(_plan(*(_todo(f"t{at}", f"일 {at}") for at in range(3)))),
        _explorer(),
    )
    await _turn(_runner(_models(orchestrator, explorer), _limited(max_todos=2)))

    answer = next(m for m in orchestrator.prompts[1] if isinstance(m, ToolMessage))
    assert (explorer.calls, TOO_MANY.split("{")[0] in str(answer.content)) == (0, True)


async def test_재계획이_상한을_넘으면_실행하지_않고_안내한다() -> None:
    explorer = _explorer()
    first, again = _plan(_todo("t1", "앞 일")), _plan(_todo("t2", "더 찾을 일"), call_id="p2")
    orchestrator = _orchestrator(first, again)
    await _turn(_runner(_models(orchestrator, explorer), _limited(max_replans=0)))

    answers = [m for m in orchestrator.prompts[2] if isinstance(m, ToolMessage)]
    assert (_goals(explorer), NO_MORE_REPLANS in str(answers[-1].content)) == (["앞 일"], True)


async def test_함께_도는_탐색은_상한씩_묶어_돈다() -> None:
    explorer = _explorer()
    plan = _plan(_todo("t1", "첫 일"), _todo("t2", "둘째 일"), _todo("t3", "셋째 일"))
    events = await _turn(
        _runner(_models(_orchestrator(plan), explorer), _limited(max_parallel_workers=2))
    )

    lines = [
        event.text for event in events if isinstance(event, ThinkingDelta) and " — " in event.text
    ]
    assert (sorted(_goals(explorer)[:2]), _goals(explorer)[2], len(lines)) == (
        ["둘째 일", "첫 일"],
        "셋째 일",
        3,
    )


async def test_보고_없이_끝난_할_일은_실패로_붙는다() -> None:
    orchestrator = _orchestrator(_plan(_todo("t1", "건우 님 일")))
    silent = ScriptedModel(replies=[AIMessage("보고 없이 멈춥니다.")])
    await _turn(_runner(_models(orchestrator, silent)))

    assert "[t1 · 실패]" in _plan_section(orchestrator, 1)


async def test_계획은_단계_줄로_서고_할_일이_끝날_때마다_진행_줄이_흐른다() -> None:
    events = await _turn(
        _runner(_models(_orchestrator(_plan(_todo("t1", "건우 님 일"))), _explorer()))
    )

    started = next(
        event for event in events if isinstance(event, ToolStarted) and event.tool == "plan.write"
    )
    done = [event.text for event in events if isinstance(event, ThinkingDelta)]
    assert (started.summary, "① 완료 — 건우 님 일" in done) == ("계획 · ① 건우 님 일", True)


async def test_checkpoint_에는_할_일과_발견만_남고_원_결과는_안_남는다() -> None:
    runner = _runner(
        _models(_orchestrator(_plan(_todo("t1", "건우 님 일"))), _searching(_report()))
    )
    await _turn(runner)

    saved = await runner._graph_for(  # noqa: SLF001 — checkpoint 를 직접 봐야 하는 자리입니다
        POLICIES.chat.select_profile(turn(note_ids=(NOTE,)))
    ).aget_state({"configurable": {"thread_id": turn().chat_id}})
    assert (saved.values["plan"][0]["status"], SAID not in str(saved.values)) == ("done", True)


async def test_맡김을_끄면_계획_도구가_안_보인다() -> None:
    off = replace(
        POLICIES,
        chat=POLICIES.chat.model_copy(
            update={"delegation": POLICIES.chat.delegation.model_copy(update={"enabled": False})}
        ),
    )
    direct = ScriptedModel(replies=[AIMessage("답입니다")])
    await _turn(_runner({"chat/scoped": direct}, off))

    assert "plan_write" not in direct.bindings[0]["tools"]
