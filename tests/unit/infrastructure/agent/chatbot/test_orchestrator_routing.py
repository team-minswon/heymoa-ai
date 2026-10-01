"""오케스트레이터가 어느 갈래로 가나.

**갈래를 늘려도 라우터가 안 바뀌는 것**이 여기서 지켜집니다. 판정은 각 갈래의
`claims`가 갖고 라우터는 "누가 맡나"만 묻습니다.

답 없는 `tool_call`이 남으면 다음 모델 호출이 400으로 죽습니다. 그래서 섞인 호출은
쪼개지 않고 한 갈래가 통째로 받습니다. 읽기가 섞였으면 남는 것까지 답하는 직결 갈래가,
아니면 거절 갈래가 받습니다.
"""

from langchain_core.messages import AIMessage, HumanMessage
from langgraph.graph import END

from heymoa.infrastructure.agent.chatbot.orchestrator.branch import Branch, ToolCall
from heymoa.infrastructure.agent.chatbot.orchestrator.routing import route, route_map


def _branch(name: str, owns: str, *, answers_leftovers: bool = False) -> Branch:
    return Branch(
        name=name,
        graph=object(),
        claims_call=lambda call: call.get("name") == owns,
        answers_leftovers=answers_leftovers,
    )


def _state(*names: str) -> dict[str, object]:
    calls = [{"name": name, "args": {}, "id": f"c{i}"} for i, name in enumerate(names)]
    return {"messages": [HumanMessage("질문"), AIMessage("", tool_calls=calls)]}


SEARCH = _branch("direct_tools", "transcripts_search", answers_leftovers=True)
LINEAR = _branch("handoff_linear", "handoff_linear")
REFUSAL = Branch(name="refusal", graph=object(), claims_call=lambda call: False)


def test_도구를_안_부르면_그게_답이다() -> None:
    state = {"messages": [HumanMessage("질문"), AIMessage("답입니다")]}
    assert route(state, [SEARCH, LINEAR], REFUSAL) == END  # type: ignore[arg-type]


def test_맡는_갈래로_보낸다() -> None:
    assert route(_state("handoff_linear"), [SEARCH, LINEAR], REFUSAL) == "handoff_linear"  # type: ignore[arg-type]


def test_한_갈래가_여러_호출을_다_맡으면_그리로_보낸다() -> None:
    state = _state("transcripts_search", "transcripts_search")
    assert route(state, [SEARCH, LINEAR], REFUSAL) == "direct_tools"  # type: ignore[arg-type]


def test_읽기와_핸드오프가_섞이면_직결_갈래가_통째로_받는다() -> None:
    """읽기는 실행하고 핸드오프에만 실패로 답합니다. 거절 갈래로 보내면 멀쩡한 읽기까지 버립니다."""
    state = _state("handoff_linear", "transcripts_search")
    assert route(state, [SEARCH, LINEAR], REFUSAL) == "direct_tools"  # type: ignore[arg-type]


def test_읽기와_지어낸_이름이_섞이면_직결_갈래가_받는다() -> None:
    state = _state("notion_create", "transcripts_search")
    assert route(state, [SEARCH, LINEAR], REFUSAL) == "direct_tools"  # type: ignore[arg-type]


def test_읽기_없이_핸드오프와_지어낸_이름이_섞이면_거절로_간다() -> None:
    """남는 것을 답하는 갈래가 맡은 호출이 없으면 그 갈래로 갈 이유가 없습니다."""
    state = _state("handoff_linear", "notion_create")
    assert route(state, [SEARCH, LINEAR], REFUSAL) == "refusal"  # type: ignore[arg-type]


def test_서로_다른_핸드오프_둘은_거절로_간다() -> None:
    github = _branch("handoff_github", "handoff_github")
    state = _state("handoff_linear", "handoff_github")
    assert route(state, [SEARCH, LINEAR, github], REFUSAL) == "refusal"  # type: ignore[arg-type]


def test_지어낸_이름은_거절로_간다() -> None:
    assert route(_state("notion_create"), [SEARCH, LINEAR], REFUSAL) == "refusal"  # type: ignore[arg-type]


def test_라우트_표에_END와_모든_갈래가_들어간다() -> None:
    routes = route_map([SEARCH, LINEAR], REFUSAL)
    assert set(routes) == {END, "direct_tools", "handoff_linear", "refusal"}


def test_갈래를_늘려도_라우터_코드가_안_바뀐다() -> None:
    """새 갈래를 목록에 넣기만 하면 라우팅이 따라옵니다."""
    notion = _branch("handoff_notion", "handoff_notion")
    state = _state("handoff_notion")
    assert route(state, [SEARCH, LINEAR, notion], REFUSAL) == "handoff_notion"  # type: ignore[arg-type]


def test_인자가_틀린_핸드오프는_그_갈래가_안_맡는다() -> None:
    """맡아 놓고 안에서 터지면 prep이 예외를 내고 턴이 통째로 죽습니다."""

    def strict(call: ToolCall) -> bool:
        args = call.get("args")
        return call.get("name") == "handoff_linear" and isinstance(args, dict) and bool(args)

    picky = Branch(name="handoff_linear", graph=object(), claims_call=strict)
    assert route(_state("handoff_linear"), [picky], REFUSAL) == "refusal"  # type: ignore[arg-type]


def _fanning(name: str, owns: str) -> Branch:
    return Branch(
        name=name,
        graph=object(),
        claims_call=lambda call: call.get("name") == owns,
        fan_out=lambda call: {"call": call["id"]},
    )


MEETINGS = _fanning("explore_meetings", "explore_meetings")
KNOWLEDGE = _fanning("explore_knowledge", "explore_knowledge")


def test_호출마다_보내는_갈래는_호출_수만큼_따로_보낸다() -> None:
    """탐색 둘을 한 응답에 부르면 서로를 기다리지 않고 함께 돕니다."""
    state = _state("explore_meetings", "explore_knowledge")

    sent = route(state, [MEETINGS, KNOWLEDGE, LINEAR], REFUSAL)  # type: ignore[arg-type]

    assert [(each.node, each.arg) for each in sent] == [  # type: ignore[union-attr]
        ("explore_meetings", {"call": "c0"}),
        ("explore_knowledge", {"call": "c1"}),
    ]


def test_호출마다_보내는_갈래와_다른_갈래가_섞이면_거절한다() -> None:
    """외부 작업은 다른 호출 없이 하나만 부릅니다. 쪼개 보내면 답 없는 호출이 남습니다."""
    state = _state("explore_meetings", "handoff_linear")

    assert route(state, [MEETINGS, LINEAR], REFUSAL) == "refusal"  # type: ignore[arg-type]
