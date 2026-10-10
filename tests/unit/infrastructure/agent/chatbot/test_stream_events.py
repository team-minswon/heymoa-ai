"""그래프의 출력이 사용자에게 무엇으로 보이나.

**사용자에게 보일 자리에 내부 식별자를 싣지 않습니다.** 모델은 `id`가 필요해서
`ToolMessage.content`에는 그대로 담기고, 여기서 만드는 요약이 그 사본입니다.
"""

from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, cast

from langchain_core.messages import AIMessage, AIMessageChunk, ToolMessage

from heymoa.application.dto.turn_events import (
    TextDelta,
    ThinkingDelta,
    ToolFinished,
    ToolStarted,
    ToolStatus,
    ToolTarget,
    TurnEvent,
)
from heymoa.application.policies.chat import ProgressLines
from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.infrastructure.agent.chatbot.branches import refusal
from heymoa.infrastructure.agent.chatbot.state import MESSAGES, PLAN, AgentState
from heymoa.infrastructure.agent.chatbot.stream.events import GraphEvents, _thinking
from heymoa.infrastructure.agent.chatbot.stream.progress_lines import ProgressMoments
from heymoa.infrastructure.agent.chatbot.stream.tool_cards import SUMMARY_CHARS, TOOL_FAILED
from heymoa.infrastructure.agent.chatbot.tool_output import normalize_output
from heymoa.infrastructure.observability import CHAT, TurnMetrics
from heymoa.infrastructure.tools import default_catalog
from heymoa.infrastructure.tools.result import succeeded_with
from tests.factories.policies import RENDERING

ANSWERS = "orchestrator"
NARRATES = "provider"
RUNS_TOOLS = "tools"

UUID = "d64901ac-1111-4a2b-8c3d-000000000001"
ROOT: tuple[str, ...] = ()


def _events(
    skips: tuple[str, ...] = (),
    references: ChatReferences | None = None,
    report_leak: Callable[[], None] = lambda: None,
) -> GraphEvents:
    return GraphEvents(
        default_catalog(RENDERING),
        lambda name: name in skips,
        RENDERING.narration_chars,
        references or ChatReferences(),
        answers=frozenset({ANSWERS}),
        hold_chars=RENDERING.plan_hold_chars,
        narrates=frozenset({NARRATES}),
        report_leak=report_leak,
    )


LONG = "가" * (RENDERING.plan_hold_chars + 1)
"""붙잡는 앞머리보다 긴 글입니다. 답 노드가 이만큼 쓰면 답으로 흘리기 시작합니다."""


def _call(
    events: GraphEvents, name: str = "linear_list_teams", call_id: str = "c1"
) -> list[TurnEvent]:
    """모델이 도구를 부른 것으로 칩니다. 끝을 내려면 시작이 먼저 나가야 합니다."""
    message = AIMessage(content="", tool_calls=[{"name": name, "id": call_id, "args": {}}])
    return list(events.from_updates(ROOT, {ANSWERS: {MESSAGES: [message]}}))


def _tool_message(
    content: str, name: str = "linear_list_teams", artifact: object = None
) -> ToolMessage:
    return ToolMessage(content=content, tool_call_id="c1", name=name, artifact=artifact)


def _finished(message: ToolMessage, node: str = RUNS_TOOLS) -> ToolFinished:
    events = _events()
    _call(events)
    found = list(events.from_updates(ROOT, {node: {MESSAGES: [message]}}))
    assert len(found) == 1 and isinstance(found[0], ToolFinished)
    return found[0]


WRITES = "linear_create_issue"
"""쓰기 도구입니다. **본문이 곧 사람이 읽을 한 줄**이라 요약으로 나갑니다."""


def test_조회_결과의_본문은_요약으로_안_나간다() -> None:
    """★ 조회 도구가 모델에게 돌려주는 것은 **덤프**이지 사람이 읽을 한 줄이 아닙니다.

    그대로 실으면 화면의 「단계」에 전사 토막과 회의록 마크다운이 통째로 앉습니다 —
    잘라 놓아서 문장 중간에서 끊기기까지 합니다. 무엇을 하는 중인지는 `tool_call_start`
    의 `summarize` 가 이미 말했고, 여기서 더할 것이 없으면 안 더합니다.
    """
    event = _finished(_tool_message("# 8/24 팀 회의 ## 요약 - 회의 맥락 변경 시 ..."))

    assert event.summary is None


def test_요약에서_UUID를_가린다() -> None:
    """쓰기 결과에 섞여 오는 `· id: <uuid>`가 SSE로 나가면 안 됩니다."""
    event = _finished(_tool_message(f"- App (APP) · id: {UUID}", WRITES))

    assert UUID not in str(event.summary)


def test_UUID를_가려도_이름은_남는다() -> None:
    """이름째로 삼키면 사용자가 무엇을 봤는지 모릅니다."""
    event = _finished(_tool_message(f"- App (APP) · id: {UUID}", WRITES))

    assert "App" in str(event.summary)


def test_라벨_없는_UUID도_가린다() -> None:
    """`· id:` 라벨을 안 붙인 새 도구가 와도 표준 UUID 형식이면 가려야 합니다."""
    event = _finished(_tool_message(f"team {UUID} 선택됨", WRITES))

    assert UUID not in str(event.summary)


def test_이슈_식별자와_링크는_안_지운다() -> None:
    """`APP-1`도 URL도 UUID 형식이 아니라 그대로 남아야 합니다."""
    event = _finished(_tool_message("APP-1 이슈를 만들었습니다: http://x/1", WRITES))

    assert event.summary == "APP-1 이슈를 만들었습니다: http://x/1"


def test_링크는_도구가_정한다() -> None:
    """**본문에서 `http`로 시작하는 단어를 집으면** 조회 결과에 섞인 남의 링크를 집습니다."""
    content, artifact = succeeded_with("APP-1 이슈를 만들었습니다: http://x/1", url="http://x/1")

    event = _finished(_tool_message(content, "linear_create_issue", artifact))

    assert event.url == "http://x/1"


def test_요약이_길면_자른다() -> None:
    """SSE 프레임 하나가 결과 전문을 실어 나르면 안 됩니다."""
    event = _finished(_tool_message("가" * 1000, WRITES))

    assert len(str(event.summary)) == SUMMARY_CHARS


def test_도구가_실패하면_상태가_error다() -> None:
    message = ToolMessage(
        content="401", tool_call_id="c1", name="linear_list_teams", status="error"
    )

    assert _finished(message).status is ToolStatus.ERROR


def test_같은_도구_결과를_두_번_안_흘린다() -> None:
    """**부모가 받는 업데이트에 서브그래프 상태 전체가 실립니다.** 안 막으면 카드가 두 번 뜹니다."""
    events = _events()
    _call(events)
    update = {RUNS_TOOLS: {MESSAGES: [_tool_message("결과")]}}

    first = list(events.from_updates(ROOT, update))
    second = list(events.from_updates(ROOT, update))

    assert len(first) == 1 and second == []


def test_거절_노드의_결과도_카드를_닫는다() -> None:
    """모델이 없는 이름을 지어내면 `refusal`이 답합니다. 안 닫으면 카드가 영영 남습니다."""
    event = _finished(_tool_message("그 도구는 지금 부를 수 없습니다"), node="refusal")

    assert event.tool_call_id == "c1"


def test_핸드오프_잔여_호출도_카드를_닫는다() -> None:
    """`collect`가 같은 메시지의 나머지 호출에 답합니다. 그 답도 카드를 닫아야 합니다."""
    event = _finished(_tool_message("하나씩 불러 주세요"), node="collect")

    assert event.tool_call_id == "c1"


def test_시작을_안_낸_호출은_끝도_안_낸다() -> None:
    """**지난 턴 이력이 부모 업데이트에 다시 실려 옵니다.** 시작을 낸 것만 끝을 냅니다."""
    found = list(_events().from_updates(ROOT, {RUNS_TOOLS: {MESSAGES: [_tool_message("결과")]}}))

    assert found == []


def test_핸드오프_도구의_결과는_안_흘린다() -> None:
    """핸드오프는 시작을 안 냈으니 `collect`가 되돌리는 답도 카드가 아닙니다."""
    events = _events(skips=("handoff",))
    _call(events, name="handoff")

    found = list(
        events.from_updates(ROOT, {"collect": {MESSAGES: [_tool_message("요약", "handoff")]}})
    )

    assert found == []


def test_거절_카드에_도구_명단을_안_싣는다() -> None:
    """거절 본문은 모델에게 주는 지시문입니다. 우리 도구 이름이 화면에 나가면 안 됩니다."""
    refused = ToolMessage(
        content="부를 수 있는 도구: linear_list_teams, handoff__notion",
        tool_call_id="c1",
        name="지어낸도구",
        status="error",
    )

    event = _finished(refused)

    assert "linear_list_teams" not in str(event.summary)


async def _instruction() -> str:
    return "이 호출은 실행하지 않았습니다."


def _runtime() -> Any:
    """거절 노드가 계측에 닿는 길만 채운 대역입니다."""
    return SimpleNamespace(context=SimpleNamespace(metrics=TurnMetrics(feature=CHAT, run_key="c")))


async def test_진짜_거절_노드의_답은_고정_문구가_된다() -> None:
    """**손으로 만든 `ToolMessage`로만 보면 갈래가 바뀌어도 안 빨개집니다.**

    거절 갈래가 `artifact`를 달거나 `status`를 안 실으면 고정 문구 자리가 지나가고
    모델용 지시문이 그대로 카드로 나갑니다. 그것을 여기서 잡습니다.
    """
    events = _events()
    call = {"name": "지어낸도구", "id": "c1", "args": {}}
    asked = AIMessage(content="", tool_calls=[call])
    list(events.from_updates(ROOT, {ANSWERS: {MESSAGES: [asked]}}))
    body = refusal.refusal_body(_instruction, ["linear_list_teams", "handoff__notion"])
    refused = await refusal.build_branch(body).graph(
        cast(AgentState, {MESSAGES: [asked]}), _runtime()
    )

    found = list(events.from_updates(ROOT, {refusal.NODE: refused}))

    assert cast(ToolFinished, found[0]).summary == TOOL_FAILED


def test_도구를_부르면_시작을_알린다() -> None:
    message = AIMessage(
        content="",
        tool_calls=[{"name": "linear_list_teams", "id": "c1", "args": {}}],
    )

    found = list(_events().from_updates(ROOT, {ANSWERS: {MESSAGES: [message]}}))

    assert [type(event) for event in found] == [ToolStarted]


def test_계약_이름으로_알린다() -> None:
    """모델이 보는 이름은 `linear_list_teams`이고 계약은 `linear.list_teams`입니다."""
    message = AIMessage(
        content="", tool_calls=[{"name": "linear_list_teams", "id": "c1", "args": {}}]
    )

    found = list(_events().from_updates(ROOT, {ANSWERS: {MESSAGES: [message]}}))

    assert found[0].tool == "linear.list_teams"  # type: ignore[union-attr]


def test_모델이_넘긴_인자를_그대로_싣는다() -> None:
    """평가가 "무엇으로 검색했는가"를 보려면 인자가 사건에 남아야 합니다."""
    message = AIMessage(
        content="",
        tool_calls=[
            {"name": "transcripts_search", "id": "c1", "args": {"query": "리팩터링", "limit": 5}}
        ],
    )

    found = list(_events().from_updates(ROOT, {ANSWERS: {MESSAGES: [message]}}))

    assert found[0].args == {"query": "리팩터링", "limit": 5}  # type: ignore[union-attr]


def test_핸드오프는_도구로_안_보인다() -> None:
    """도구로 생겼지만 사용자에게는 도구가 아닙니다. 그 안에서 불린 것이 따로 나갑니다."""
    message = AIMessage(content="", tool_calls=[{"name": "handoff", "id": "c1", "args": {}}])

    found = list(_events(skips=("handoff",)).from_updates(ROOT, {ANSWERS: {MESSAGES: [message]}}))

    assert found == []


def _chunk(content: str, calls: bool = False) -> tuple[Any, dict[str, str]]:
    """답 노드가 흘린 조각입니다. `calls` 면 도구 호출 조각을 같이 싣습니다."""
    from langchain_core.messages import AIMessageChunk

    pieces = [{"name": "linear_list_teams", "args": "", "id": "c1", "index": 0}] if calls else []
    return AIMessageChunk(content=content, tool_call_chunks=pieces), {"langgraph_node": ANSWERS}


def test_답_노드가_앞머리를_넘기면_바로_흘린다() -> None:
    """첫 글자 지연 기준이 답 본문에도 걸립니다. 도구 없이 답하는 턴도 끝까지 기다리지 않습니다."""
    found = list(_events().from_messages(ROOT, _chunk(LONG)))

    assert found == [TextDelta(LONG)]


def test_답_노드의_앞머리는_도구를_부르는지_드러날_때까지_붙잡는다() -> None:
    found = list(_events().from_messages(ROOT, _chunk("출시일을 찾아보겠습니다.")))

    assert found == []


def test_붙잡은_앞머리는_도구_없이_끝나면_답으로_흘린다() -> None:
    events = _events()
    list(events.from_messages(ROOT, _chunk("둘입니다.")))

    found = list(events.from_updates(ROOT, {ANSWERS: {MESSAGES: [AIMessage("둘입니다.")]}}))

    assert found == [TextDelta("둘입니다.")]


def test_붙잡는_동안_도구_호출이_오면_그_글은_진행_줄로_흘린다() -> None:
    """도구 앞 계획 문장이 답 본문에 섞이면 답이 두 덩어리로 읽힙니다."""
    events = _events()
    list(events.from_messages(ROOT, _chunk("출시일을 찾아보겠습니다.")))
    list(events.from_messages(ROOT, _chunk("", calls=True)))
    message = AIMessage(
        "출시일을 찾아보겠습니다.",
        tool_calls=[{"name": "linear_list_teams", "id": "c1", "args": {}}],
    )

    found = list(events.from_updates(ROOT, {ANSWERS: {MESSAGES: [message]}}))

    assert found[0] == ThinkingDelta("출시일을 찾아보겠습니다." + "\n")


def test_도구_호출을_본_응답의_뒤_글은_답으로_흘리지_않는다() -> None:
    events = _events()
    list(events.from_messages(ROOT, _chunk("찾겠습니다.", calls=True)))

    assert list(events.from_messages(ROOT, _chunk(LONG))) == []


def test_답으로_흘린_뒤_도구를_부르면_샌_계획_문장으로_센다() -> None:
    """앞머리보다 긴 계획 문장은 답에 샙니다. 지시문은 한 문장을 요구하니 새면 지표로 봅니다."""
    leaks: list[int] = []
    events = _events(report_leak=lambda: leaks.append(1))
    list(events.from_messages(ROOT, _chunk(LONG)))
    message = AIMessage(LONG, tool_calls=[{"name": "linear_list_teams", "id": "c1", "args": {}}])

    list(events.from_updates(ROOT, {ANSWERS: {MESSAGES: [message]}}))

    assert leaks == [1]


def test_계획_문장은_호출이_확정될_때_생각으로_흘린다() -> None:
    """**모아 뒀다 냅니다.** 도구를 안 부르면 계획이 아니라 그냥 답입니다.

    `TextDelta`가 아니라 `ThinkingDelta`인 것이 요점입니다 — 예전에는 둘이 같은 채널로 나가서
    계획 문장이 답변 본문에 섞였습니다.
    """
    from langchain_core.messages import AIMessageChunk

    events = _events()
    list(
        events.from_messages(
            ROOT, (AIMessageChunk(content="찾아볼게요"), {"langgraph_node": NARRATES})
        )
    )
    message = AIMessage(
        content="", tool_calls=[{"name": "linear_list_teams", "id": "c1", "args": {}}]
    )

    found = list(events.from_updates(ROOT, {NARRATES: {MESSAGES: [message]}}))

    assert found[0] == ThinkingDelta("찾아볼게요" + "\n")


def test_계획_문장이_정책_상한을_넘으면_코드가_자른다() -> None:
    """화면 단계 줄에 그대로 서는 문장입니다. 프롬프트의 글자 수 지시에 기대지 않습니다."""
    from langchain_core.messages import AIMessageChunk

    events = _events()
    long = "가" * (RENDERING.narration_chars + 20)
    list(events.from_messages(ROOT, (AIMessageChunk(content=long), {"langgraph_node": NARRATES})))
    message = AIMessage(
        content="", tool_calls=[{"name": "linear_list_teams", "id": "c1", "args": {}}]
    )

    found = list(events.from_updates(ROOT, {NARRATES: {MESSAGES: [message]}}))

    assert found[0] == ThinkingDelta("가" * RENDERING.narration_chars + "…\n")


def test_완성된_메시지는_다시_안_흘린다() -> None:
    """노드가 반환한 메시지도 이 스트림으로 옵니다. 같이 흘리면 답이 두 벌 나갑니다."""
    found = list(
        _events().from_messages(ROOT, (AIMessage(content="답"), {"langgraph_node": ANSWERS}))
    )

    assert found == []


def test_블록_목록에서도_텍스트를_흘린다() -> None:
    """`content`가 블록으로 오면 텍스트 블록만 흘립니다."""
    from langchain_core.messages import AIMessageChunk

    chunk = AIMessageChunk(content=[{"type": "text", "text": LONG}])

    found = list(_events().from_messages(ROOT, (chunk, {"langgraph_node": ANSWERS})))

    assert found == [TextDelta(LONG)]


def test_빈_결과는_실패가_아니다() -> None:
    """ "그 제목으로 찾은 이슈가 없습니다"는 정상 응답입니다. 실패로 세면 provider가 일찍 끊깁니다."""
    event = _finished(_tool_message("그 제목으로 찾은 이슈가 없습니다.", "linear_search_issues"))

    assert event.status is ToolStatus.SUCCESS


def test_조회_결과에_섞인_링크는_안_집는다() -> None:
    """**본문에서 `http`로 시작하는 단어를 집던 방식은** 남의 링크를 "만든 리소스"로 내보냈습니다."""
    content, artifact = succeeded_with("- APP-1 배포 수정 (Todo) http://x/1")

    event = _finished(_tool_message(content, "linear_search_issues", artifact))

    assert event.url is None


def test_조회_결과는_시작이_말한_한_줄에_건수를_더한다() -> None:
    """★ **결과가 아무 말도 안 하면 「너무 간단」해집니다.**

    조회 도구의 본문은 모델용 덤프라 요약으로 못 싣습니다. 그렇다고 아무것도 안 실으면
    화면의 단계 줄은 「전사 검색」에서 멈춰, **찾았는지 못 찾았는지를 답 본문까지 읽어야**
    압니다. ChatGPT 의 「Searched 5 sites」, Claude 의 「Read file (120 lines)」가 같은 자리입니다.

    시작이 말한 한 줄을 그대로 두고 **건수만** 뒤에 붙입니다 — 뜻이 안 바뀌므로 끝나는
    순간 글자가 딴것으로 치환되지 않습니다.
    """
    events = _events()
    _call(events, name="transcripts_search")
    message = _tool_message(
        "본문 덤프", name="transcripts_search", artifact=succeeded_with("x", found=3)[1]
    )

    found = list(events.from_updates(ROOT, {RUNS_TOOLS: {MESSAGES: [message]}}))

    assert cast(ToolFinished, found[0]).summary == "스크립트 검색 · 3건"


def test_건수가_없으면_요약을_안_만든다() -> None:
    """건수를 안 세는 조회 도구는 예전 그대로입니다 — 시작이 말한 한 줄만 남습니다."""
    message = _tool_message("본문 덤프", artifact=succeeded_with("x")[1])

    assert _finished(message).summary is None


def test_한_건도_못_찾은_것도_말한다() -> None:
    """**`0건`이 가장 쓸모 있는 값입니다.** 「찾아봤지만 없었다」와 「안 찾아봤다」가
    갈립니다. `0` 을 거짓으로 취급해 빠뜨리기 쉬운 자리라 검사로 못박습니다."""
    events = _events()
    _call(events, "linear_search_issues")
    message = _tool_message(
        "없습니다", name="linear_search_issues", artifact=succeeded_with("x", found=0)[1]
    )

    found = list(events.from_updates(ROOT, {RUNS_TOOLS: {MESSAGES: [message]}}))

    assert cast(ToolFinished, found[0]).summary == "Linear 이슈 검색 · 0건"


def _started_note(note: str, references: ChatReferences) -> ToolStarted:
    message = AIMessage(
        content="", tool_calls=[{"name": "meeting_summary", "id": "c1", "args": {"note": note}}]
    )
    found = list(
        _events(references=references).from_updates(ROOT, {ANSWERS: {MESSAGES: [message]}})
    )
    return cast(ToolStarted, found[0])


def test_회의록_칩은_번호가_아니라_id_를_가리킨다() -> None:
    """모델은 번호로 부르고 web 은 id 로 그 회의록을 엽니다. 번호를 그대로 실으면 칩이 안 열립니다."""
    references = ChatReferences()
    references.notes.label_of("0NOTE00000007")

    assert _started_note("N1", references).target == ToolTarget(kind="note", id="0NOTE00000007")


def test_표에_없는_번호로_불러도_칩만_비고_시작은_나간다() -> None:
    """모델이 지어낸 번호에 스트림이 죽으면 그 턴 전체가 사라집니다. 도구가 실패로 답합니다."""
    started = _started_note("N9", ChatReferences())

    assert (started.target, started.tool) == (None, "meeting.summary")


def _answer_deltas(events: GraphEvents, pieces: list[str]) -> str:
    """답 노드가 조각을 흘리고 끝낸 것으로 칩니다. 나간 `TextDelta` 를 잇습니다."""
    from langchain_core.messages import AIMessageChunk

    found: list[TurnEvent] = []
    for piece in pieces:
        found += events.from_messages(
            ROOT, (AIMessageChunk(content=piece), {"langgraph_node": ANSWERS})
        )
    done = AIMessage(content="".join(pieces))
    found += events.from_updates(ROOT, {ANSWERS: {MESSAGES: [done]}})
    return "".join(each.delta for each in found if isinstance(each, TextDelta))


def test_조각_사이에서_갈린_인용_표식이_화면에_안_나간다() -> None:
    """표식은 checkpoint 에만 남습니다. 조각이 `[N` / `3]` 으로 갈려도 한 글자도 새지 않습니다."""
    pieces = [LONG + "맡기로 했습니다 [N", "3]."]

    assert _answer_deltas(_events(), pieces) == LONG + "맡기로 했습니다."


def test_답이_끝나면_붙잡아_둔_꼬리를_흘린다() -> None:
    """닫히지 않은 `[N` 은 표식이 아닙니다. 붙잡은 채 턴이 끝나면 글자가 사라집니다."""
    assert _answer_deltas(_events(), [LONG + "목록은 [N"]) == LONG + "목록은 [N"


def _bounded_write(text: str) -> ToolMessage:
    """상태에 들어간 모양 그대로의 쓰기 결과입니다. 경계가 자료 태그를 붙였습니다."""
    content, artifact = succeeded_with(text)
    output = normalize_output(default_catalog(RENDERING), _tool_message(content, WRITES, artifact))
    assert isinstance(output, ToolMessage)
    return output


def test_쓰기_카드_요약에_자료_태그가_안_나간다() -> None:
    event = _finished(_bounded_write("APP-1 이슈를 만들었습니다"))

    assert "<evidence" not in str(event.summary)


def test_쓰기_카드_요약의_상한은_태그를_뺀_본문으로_센다() -> None:
    """태그째로 자르면 상한의 앞자리를 태그가 먹어 실제 결과가 그만큼 잘립니다."""
    event = _finished(_bounded_write("가" * 1000))

    assert event.summary == "가" * SUMMARY_CHARS


def _holding_events() -> GraphEvents:
    """고쳐 쓰기를 켠 조립입니다. 답 노드의 글을 끝날 때까지 모아 둡니다."""
    return GraphEvents(
        default_catalog(RENDERING),
        lambda name: False,
        RENDERING.narration_chars,
        ChatReferences(),
        answers=frozenset(),
        hold_chars=RENDERING.plan_hold_chars,
        narrates=frozenset({NARRATES}),
        holds=frozenset({ANSWERS}),
    )


def test_모아_두는_답은_조각을_흘리지_않는다() -> None:
    """조각은 고치기 전 답의 것입니다. 흘리면 고친 답과 이어 붙어 두 벌이 나갑니다."""
    from langchain_core.messages import AIMessageChunk

    found = list(
        _holding_events().from_messages(
            ROOT, (AIMessageChunk(content="처음 답"), {"langgraph_node": ANSWERS})
        )
    )

    assert found == []


def test_모아_두는_답은_노드가_끝낸_답을_표식_걷고_흘린다() -> None:
    """노드가 고쳐 썼으면 상태에 남는 것은 고친 답입니다. 그것이 저장될 답과 같은 글입니다."""
    events = _holding_events()
    events.from_messages(ROOT, (AIMessage(content="처음 답 [N99]"), {"langgraph_node": ANSWERS}))
    done = AIMessage(content="고친 답입니다 [N1].")

    found = list(events.from_updates(ROOT, {ANSWERS: {MESSAGES: [done]}}))

    assert found == [TextDelta("고친 답입니다.")]


def test_왕복_사이의_답은_줄을_바꿔_잇는다() -> None:
    """handoff 앞 안내와 돌아온 뒤의 답이 띄어쓰기 없이 붙지 않게 합니다."""
    events = _events()
    first = _answer_deltas(events, ["요청드리겠습니다."])

    second = _answer_deltas(events, ["접근 가능한 저장소는 둘입니다."])

    assert first + second == "요청드리겠습니다.\n접근 가능한 저장소는 둘입니다."


def test_앞_답이_공백으로_끝나면_줄을_더하지_않는다() -> None:
    events = _events()
    first = _answer_deltas(events, ["요청드리겠습니다.\n"])

    second = _answer_deltas(events, ["둘입니다."])

    assert first + second == "요청드리겠습니다.\n둘입니다."


def test_재개한_답도_앞_조각의_끝을_보고_잇는다() -> None:
    """승인 뒤 재개는 새 번역기입니다. 앞 조각이 흘린 끝을 모르면 잇는 줄을 빠뜨립니다."""
    events = _events()
    events.continue_answer("요청드리겠습니다.")

    assert _answer_deltas(events, ["만들었습니다."]) == "\n만들었습니다."


def test_모아_두는_답도_왕복_사이를_줄로_잇는다() -> None:
    events = _holding_events()
    list(events.from_updates(ROOT, {ANSWERS: {MESSAGES: [AIMessage(content="찾겠습니다.")]}}))

    found = list(events.from_updates(ROOT, {ANSWERS: {MESSAGES: [AIMessage(content="둘입니다.")]}}))

    assert found == [TextDelta("\n둘입니다.")]


def test_앞머리_한도와_같은_길이의_글은_아직_붙잡는다() -> None:
    """한도까지는 계획 문장일 수 있습니다. 한 글자 일찍 흘리면 그 계획 문장이 답에 섞입니다."""
    found = list(_events().from_messages(ROOT, _chunk("가" * RENDERING.plan_hold_chars)))

    assert found == []


def test_앞머리를_넘긴_순간_붙잡아_둔_조각까지_표식을_걷고_흘린다() -> None:
    """한도 직전에 표식이 반쯤 걸려 있어도 붙잡은 앞머리 전체가 한 번에 나가야 글자가 안 빠집니다."""
    head = "가" * (RENDERING.plan_hold_chars - 2) + "[N"

    assert _answer_deltas(_events(), [head, "1]입니다."]) == head[:-2] + "입니다."


def test_핸드오프를_부르는_응답의_계획_문장도_진행_줄로_흘린다() -> None:
    """핸드오프는 단계 줄로 안 서지만, 오케스트레이터의 계획 문장은 사용자에게 하는 말이라 버리지 않습니다."""
    events = _events(skips=("handoff_linear",))
    list(events.from_messages(ROOT, _chunk("Linear에 이슈를 만들겠습니다.")))
    list(events.from_messages(ROOT, _chunk("", calls=True)))
    message = AIMessage(
        "Linear에 이슈를 만들겠습니다.",
        tool_calls=[{"name": "handoff_linear", "id": "c1", "args": {}}],
    )

    found = list(events.from_updates(ROOT, {ANSWERS: {MESSAGES: [message]}}))

    assert found == [ThinkingDelta("Linear에 이슈를 만들겠습니다." + "\n")]


def test_모아_두는_답이_도구를_같이_부르면_그_글은_진행_줄로_흘린다() -> None:
    """고쳐 쓰기를 켠 조립에서도 계획 문장이 답 본문과 저장되는 답에 섞이면 안 됩니다."""
    message = AIMessage(
        "출시일을 찾아보겠습니다.",
        tool_calls=[{"name": "linear_list_teams", "id": "c1", "args": {}}],
    )

    found = list(_holding_events().from_updates(ROOT, {ANSWERS: {MESSAGES: [message]}}))

    assert found[0] == ThinkingDelta("출시일을 찾아보겠습니다." + "\n")


def _explorer_events() -> GraphEvents:
    """조립과 같은 갈림입니다. 위임·보고는 단계 줄로 안 서고, 보고는 결과를 돌려주는 호출입니다."""
    return GraphEvents(
        default_catalog(RENDERING),
        lambda name: name in {"meetings_explore", "report_findings"},
        RENDERING.narration_chars,
        ChatReferences(),
        answers=frozenset({ANSWERS}),
        hold_chars=RENDERING.plan_hold_chars,
        narrates=frozenset({NARRATES}),
        hands_back=lambda name: name == "report_findings",
    )


def test_위임만_부른_오케스트레이터의_문장은_진행_줄로_흘린다() -> None:
    """위임은 단계 줄로 안 서지만 그 앞 「…찾아볼게요」는 사용자에게 하는 말입니다."""
    message = AIMessage(
        content="회의에서 찾아볼게요",
        tool_calls=[{"name": "meetings_explore", "id": "c1", "args": {}}],
    )

    found = list(_explorer_events().from_updates(ROOT, {ANSWERS: {MESSAGES: [message]}}))

    assert found == [ThinkingDelta("회의에서 찾아볼게요" + "\n")]


def test_보고만_부른_응답의_앞_문장은_버린다() -> None:
    """보고 앞 문장은 오케스트레이터에게 하는 말입니다."""
    from langchain_core.messages import AIMessageChunk

    events = _explorer_events()
    list(
        events.from_messages(
            ROOT, (AIMessageChunk(content="정리해서 보고할게요"), {"langgraph_node": NARRATES})
        )
    )
    message = AIMessage(
        content="", tool_calls=[{"name": "report_findings", "id": "c1", "args": {}}]
    )

    assert list(events.from_updates(ROOT, {NARRATES: {MESSAGES: [message]}})) == []


def test_번호가_든_진행_줄은_세고_번호를_회의_제목으로_바꾼다() -> None:
    """번호는 내부 표기라 화면에 내지 않습니다(APP-928). 세는 값은 지시문이 지켜지는지 보는 자리라
    바꾸기 전 글로 셉니다. 내부 말(「전사」)은 세기만 하고 고치지 않습니다(APP-848)."""
    counted: list[tuple[int, int]] = []
    references = ChatReferences()
    references.named(references.notes.label_of("0NOTE1"), "출시 회의")
    events = GraphEvents(
        default_catalog(RENDERING),
        lambda name: False,
        RENDERING.narration_chars,
        references,
        answers=frozenset({ANSWERS}),
        hold_chars=RENDERING.plan_hold_chars,
        narrates=frozenset({NARRATES}),
        report_wording=lambda numbers, terms: counted.append((numbers, terms)),
    )
    message = AIMessage(
        content="N1 전사를 볼게요",
        tool_calls=[{"name": "transcripts_search", "id": "c1", "args": {}}],
    )

    found = list(events.translate_event("updates", ROOT, {ANSWERS: {MESSAGES: [message]}}))

    assert (found[0], counted[0]) == (ThinkingDelta("출시 회의 전사를 볼게요" + "\n"), (1, 1))


def test_체크포인트에서_dict_로_돌아온_위임_결과도_결론_줄을_낸다() -> None:
    """재개된 대화에서는 artifact 가 dict 로 돌아옵니다. 그때도 탐색 결론이 빠지면 안 됩니다."""
    restored = ToolMessage(
        content="보고",
        tool_call_id="d1",
        name="meetings_explore",
        artifact={"text": "보고", "outcome": "제출일은 11월 17일이에요"},
    )

    found = list(_events().from_updates(ROOT, {ANSWERS: {MESSAGES: [restored]}}))

    assert ThinkingDelta("제출일은 11월 17일이에요" + "\n") in found


def test_쓰기_결과의_결론_한_줄은_카드에만_서고_진행_줄로_다시_서지_않는다() -> None:
    written = ToolMessage(
        content="할 일을 바꿨습니다.",
        tool_call_id="w1",
        name="heymoa_update_task",
        artifact={"text": "할 일을 바꿨습니다.", "outcome": "‘보고서 초안’ 할 일을 바꿨어요."},
    )

    found = list(_events().from_updates(ROOT, {ANSWERS: {MESSAGES: [written]}}))

    assert not any(isinstance(event, ThinkingDelta) for event in found)


def test_생각_줄은_개행으로_끝나_이어_붙어도_경계가_남는다() -> None:
    first, second = [*_thinking("찾은 내용을 정리하고 있어요"), *_thinking("MCP는 연결해요")]

    assert (first.text + second.text).splitlines() == [
        "찾은 내용을 정리하고 있어요",
        "MCP는 연결해요",
    ]


def _renaming_events(counted: list[tuple[int, int]]) -> GraphEvents:
    references = ChatReferences()
    references.named(references.notes.label_of("0NOTE1"), "출시 회의")
    return GraphEvents(
        default_catalog(RENDERING),
        lambda name: False,
        RENDERING.narration_chars,
        references,
        answers=frozenset({ANSWERS}),
        hold_chars=RENDERING.plan_hold_chars,
        narrates=frozenset({NARRATES}),
        report_wording=lambda numbers, terms: counted.append((numbers, terms)),
    )


def test_번호표에_없는_같은_꼴은_그대로_둔다() -> None:
    """「N95 마스크」는 사용자가 쓴 말일 수 있습니다. 표에 없는 번호는 건드리지 않습니다."""
    message = AIMessage(
        content="N95 마스크를 찾아볼게요",
        tool_calls=[{"name": "transcripts_search", "id": "c1", "args": {}}],
    )

    found = list(
        _renaming_events([]).translate_event("updates", ROOT, {ANSWERS: {MESSAGES: [message]}})
    )

    assert found[0] == ThinkingDelta("N95 마스크를 찾아볼게요" + "\n")


def test_조각으로_갈린_번호도_답에서_이름으로_바뀐다() -> None:
    """「N」과 「1 회의에서」가 다른 조각으로 와도 한 번에 바꾼 것과 같아야 합니다."""
    counted: list[tuple[int, int]] = []
    events = _renaming_events(counted)
    pieces = ["결론은 금요일입니다. ", "N", "1에서 정했습니다", "."]

    streamed = "".join(
        event.delta
        for piece in pieces
        for event in events.translate_event(
            "messages", ROOT, (AIMessageChunk(content=piece), {"langgraph_node": ANSWERS})
        )
        if isinstance(event, TextDelta)
    )
    streamed += "".join(
        event.delta
        for event in events.translate_event(
            "updates", ROOT, {ANSWERS: {MESSAGES: [AIMessage(content="".join(pieces))]}}
        )
        if isinstance(event, TextDelta)
    )

    assert (streamed, counted) == ("결론은 금요일입니다. 출시 회의에서 정했습니다.", [(1, 0)])


def _plan_todo(id: str, status: str) -> dict[str, object]:
    return {
        "id": id,
        "goal": id,
        "headline": id,
        "worker": "meetings",
        "notes": [],
        "depends_on": [],
        "status": status,
        "finding": "",
    }


def test_계획이_끝난_갱신에_위임_결과가_같이_와도_답_줄은_한_번이다() -> None:
    """계획이 끝난 갱신 하나에 마지막 할 일의 위임과 그 결과가 같이 실립니다. 같은 줄이 두 번 서면
    답을 쓴다고 해 놓고 또 무언가 하는 것처럼 보입니다(APP-928 스모크에서 발견)."""
    events = GraphEvents(
        default_catalog(RENDERING),
        lambda name: False,
        RENDERING.narration_chars,
        ChatReferences(),
        answers=frozenset({ANSWERS}),
        hold_chars=RENDERING.plan_hold_chars,
        narrates=frozenset({NARRATES}),
        delegates=lambda name: name.endswith("_explore"),
        progress=ProgressMoments(ProgressLines(reporting="정리", answering="답")),
    )
    list(
        events.from_updates(
            ROOT, {"plan": {PLAN: [_plan_todo("t1", "done"), _plan_todo("t2", "pending")]}}
        )
    )
    delegated = AIMessage(
        content="", tool_calls=[{"name": "meetings_explore", "id": "w2", "args": {}}]
    )
    returned = ToolMessage(content="보고", tool_call_id="w2", name="meetings_explore")

    found = list(
        events.from_updates(
            ROOT,
            {
                "plan": {
                    PLAN: [_plan_todo("t1", "done"), _plan_todo("t2", "done")],
                    MESSAGES: [delegated, returned],
                }
            },
        )
    )

    assert [e.text for e in found if isinstance(e, ThinkingDelta)].count("답\n") == 1


def test_번호를_이름으로_바꿔_길어진_계획_문장도_화면_한_줄을_넘지_않는다() -> None:
    """번호가 긴 회의 제목으로 바뀌면 상한 안이던 문장이 넘칩니다. 바꾼 뒤에 다시 자릅니다."""
    references = ChatReferences()
    references.named(references.notes.label_of("0NOTE1"), "가" * RENDERING.narration_chars)
    events = GraphEvents(
        default_catalog(RENDERING),
        lambda name: False,
        RENDERING.narration_chars,
        references,
        answers=frozenset({ANSWERS}),
        hold_chars=RENDERING.plan_hold_chars,
        narrates=frozenset({NARRATES}),
    )
    message = AIMessage(
        content="N1 볼게요", tool_calls=[{"name": "transcripts_search", "id": "c1", "args": {}}]
    )

    found = list(events.translate_event("updates", ROOT, {ANSWERS: {MESSAGES: [message]}}))

    assert len(found[0].text.removesuffix("\n")) <= RENDERING.narration_chars + 1  # type: ignore[union-attr]


def test_바로_앞과_같은_진행_줄은_다시_내지_않는다() -> None:
    """같은 때를 알리는 자리가 둘인 갱신에서 같은 줄이 연달아 섰습니다(APP-928 전체 측정에서 3턴)."""
    events = _events()
    line = ThinkingDelta("찾은 내용으로 답을 쓰고 있어요")
    events.from_updates = lambda namespace, item: iter([line, line])  # type: ignore[method-assign]

    assert list(events.translate_event("updates", ROOT, {})) == [line]
