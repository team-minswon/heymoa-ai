"""heymoa 쓰기의 승인 카드 ⇔ 실제 요청. 20개 도구마다 실제로 보낸 요청의 대상과 본문 값이 카드에 빠짐없이 있는가.

카드는 승인 노드가 얹는 바뀌기 전 값(`BEFORE`)과 모델 인자로 만들고, 요청은 같은 값을 state 에 둔 채 도구를
실제로 돌려 받습니다. 둘을 따로 만들어 비교해야 카드가 요청과 갈라지는 날 이 시험이 깨집니다.
"""

import json
import re
from typing import Any

import httpx
import pytest
from langchain_core.messages import AIMessage
from langgraph.graph import START, StateGraph
from langgraph.prebuilt import ToolNode

from heymoa.infrastructure.agent.chatbot.state import (
    APPROVAL_IDS,
    BEFORES,
    NAMES,
    PROVIDER_MESSAGES,
    ProviderState,
)
from heymoa.infrastructure.server.agent_api import AgentApi
from heymoa.infrastructure.tools.heymoa import tool_specs
from heymoa.infrastructure.tools.heymoa.args import LABEL as LABEL_PATTERN
from heymoa.infrastructure.tools.heymoa.args import TSID as TSID_PATTERN
from heymoa.infrastructure.tools.heymoa.calls import CARD_DIGEST, args_digest
from heymoa.infrastructure.tools.heymoa.cards import _VALUES, BEFORE, NAMED, summary_of
from heymoa.infrastructure.tools.heymoa.names import UNNAMED, read_names, tail_of
from heymoa.infrastructure.tools.result import ToolResult
from tests.factories.chat import WORKSPACE_ID, context
from tests.factories.policies import RENDERING, tool_deps

N = "0N0TE00000001"
P = "0PR0JECT00001"
T = "0TASK00000001"
T2 = "0TASK00000002"
R = "0REV1EW000001"
U = "0VSER00000001"
G = "0GVEST0000001"
A = "0AGENDA000001"
S = "0SEGMENT00001"
X = "0N0T1F1CAT001"

NAMED_IDS = {
    N: "주간 회의",
    P: "출시",
    T: "보고서 초안",
    T2: "다른 할 일",
    R: "배포 결정",
    U: "김멤버",
    "0VSER00000002": "이멤버",
    G: "김손님",
    A: "출시 일정",
}
"""카드 전에 읽은 이름입니다. 발언·알림은 읽을 이름이 없어 일반 명사로 섭니다."""

TASK_BEFORE = {
    "content": "보고서 초안",
    "due": "2026-10-17",
    "assignee": None,
    "taskStatus": "OPEN",
}
ITEM_BEFORE = {"content": "배포 결정", "due": None, "assignee": None, "included": True}
MAIL_BODY = "안녕하세요.\n오늘 회의에서 정한 것을 보냅니다.\n" + "긴 줄 " * 80

CASES: dict[str, tuple[dict[str, Any], Any]] = {
    "heymoa_create_note": ({"project_id": P, "title": "주간 회의"}, None),
    "heymoa_update_note": ({"note_id": N, "title": "새 제목"}, {"title": "옛 제목"}),
    "heymoa_create_agenda": ({"note_id": N, "content": "출시 일정"}, None),
    "heymoa_update_agenda": (
        {"note_id": N, "agenda_id": A, "content": "출시 일정 확정"},
        {"content": "출시 일정"},
    ),
    "heymoa_delete_agenda": ({"note_id": N, "agenda_id": A}, {"content": "지울 안건 본문"}),
    "heymoa_replace_note_participants": (
        {"note_id": N, "user_ids": [U]},
        {"userIds": ["0VSER00000002"]},
    ),
    "heymoa_create_note_guest_participant": ({"note_id": N, "display_name": "김손님"}, None),
    "heymoa_replace_note_guest_participants": ({"note_id": N, "guest_ids": [G]}, {"guestIds": [G]}),
    "heymoa_create_review_item": (
        {
            "note_id": N,
            "kind": "ACTION_ITEM",
            "content": "릴리스 노트 작성",
            "due": "2026-10-20",
            "assignee": {"type": "USER", "id": U},
        },
        None,
    ),
    "heymoa_update_review_item": (
        {"note_id": N, "item_id": R, "included": False, "clear_due": True},
        ITEM_BEFORE,
    ),
    "heymoa_batch_update_review_items": (
        {
            "note_id": N,
            "items": [
                {"item_id": R, "content": "배포 결정(수정)"},
                {"item_id": R, "assignee": {"type": "SPEAKER_LABEL", "label": "B"}},
            ],
        },
        [ITEM_BEFORE, {**ITEM_BEFORE, "content": "두 번째"}],
    ),
    "heymoa_create_task": (
        {"project_id": P, "content": "QA 체크리스트", "assignee": {"type": "GUEST", "id": G}},
        None,
    ),
    "heymoa_update_task": (
        {"project_id": P, "task_id": T, "task_status": "COMPLETED", "due": "2026-10-21"},
        TASK_BEFORE,
    ),
    "heymoa_batch_create_tasks": (
        {
            "items": [
                {"project_id": P, "content": "첫째"},
                {"project_id": P, "content": "둘째", "due": "2026-11-01"},
                {"project_id": P, "content": "셋째"},
            ]
        },
        None,
    ),
    "heymoa_batch_update_tasks": (
        {
            "items": [
                {"project_id": P, "task_id": T, "assignee": {"type": "USER", "id": U}},
                {"project_id": P, "task_id": T2, "clear_due": True},
            ]
        },
        [TASK_BEFORE, {**TASK_BEFORE, "content": "다른 할 일"}],
    ),
    "heymoa_assign_speakers": (
        {"note_id": N, "assignments": [{"label": "A", "user_id": U}, {"label": "B"}]},
        None,
    ),
    "heymoa_assign_speaker_label": ({"note_id": N, "label": "C", "guest_id": G}, None),
    "heymoa_assign_segment_speaker": ({"note_id": N, "segment_id": S, "user_id": U}, None),
    "heymoa_mark_notification_read": ({"notification_id": X}, None),
    "heymoa_send_note_result_mail": (
        {
            "note_id": N,
            "audience": "NOTE_PARTICIPANTS",
            "subject": "주간 회의 결과",
            "body": MAIL_BODY,
        },
        {"recipients": ["김멤버", "이멤버"], "userIds": [U, "0VSER00000002"]},
    ),
}

TSID = re.compile(TSID_PATTERN)
ANY_TSID = re.compile(TSID_PATTERN.strip("^$"))
LABEL = re.compile(LABEL_PATTERN)
SPECS = {spec.name: spec for spec in tool_specs(RENDERING) if spec.kind == "write"}


def test_시험이_20개_도구를_모두_덮는다() -> None:
    assert set(CASES) == set(SPECS)


async def _sent(name: str, args: dict[str, Any], before: Any) -> httpx.Request:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        data = {"data": {}, "target": {"kind": "TASK", "id": T}}
        return httpx.Response(200, json={"success": True, "data": data, "error": None})

    api = AgentApi(
        httpx.AsyncClient(base_url="http://server", transport=httpx.MockTransport(handler)),
        "token",
        None,
    )
    builder = StateGraph(ProviderState)
    tool = SPECS[name].build(tool_deps(heymoa=api))
    builder.add_node("tools", ToolNode([tool], messages_key=PROVIDER_MESSAGES))
    builder.add_edge(START, "tools")
    state: dict[str, Any] = {
        PROVIDER_MESSAGES: [AIMessage("", tool_calls=[{"id": "c1", "name": name, "args": args}])],
        APPROVAL_IDS: {"c1": "0APPR0VAL0001"},
        BEFORES: {"c1": before},
        NAMES: {"c1": await _digest(name, args, before)},
    }
    await builder.compile().ainvoke(state, context=context())  # type: ignore[call-overload]
    assert len(seen) == 1, f"{name} 이 요청을 보내지 않았습니다"
    return seen[0]


async def _digest(name: str, args: dict[str, Any], before: Any) -> dict[str, str]:
    """준비 노드가 남기는, 카드를 만든 인자와 카드의 지문입니다. 이름은 이 시험의 이름 표로 읽었다고 둡니다."""
    hook = SPECS[name].names
    assert hook is not None
    card = SPECS[name].card({**args, BEFORE: before, NAMED: NAMED_IDS})  # type: ignore[misc]
    found = await hook(args, before, tool_deps(), context())
    return {**NAMED_IDS, **found, CARD_DIGEST: args_digest({"card": card})}


def _structured(name: str, names: dict[str, str] = NAMED_IDS) -> dict[str, Any]:
    args, before = CASES[name]
    card = SPECS[name].card({**args, BEFORE: before, NAMED: names})  # type: ignore[misc]
    assert card is not None
    return dict(card)


def _card(name: str, names: dict[str, str] = NAMED_IDS) -> str:
    """카드에 보이는 글 전부입니다(제목·대상·경고·줄·본문)."""
    card = _structured(name, names)
    items = card.get("items") or []
    rows = [
        _row(row) for row in [*card["fields"], *(row for each in items for row in each["fields"])]
    ]
    heads = [f"{each['title']} {each.get('target', '')}" for each in items]
    body = card.get("body") or {}
    parts = [card["title"], card.get("target", ""), card.get("warning", ""), *heads, *rows]
    return "\n".join([*parts, body.get("text", "")])


def _row(row: dict[str, Any]) -> str:
    if "value" in row:
        return f"{row['label']}: {row['value']}"
    if "after" in row:
        return f"{row['label']}: {row['before']} → {row['after']}"
    names = [*row.get("added", []), *row.get("removed", []), *row.get("kept", [])]
    return f"{row['label']}: {', '.join(names)}"


def _shown(leaf: str) -> str:
    """카드에 적히는 모양입니다. id 는 이름으로, 이름이 없는 id 는 일반 명사로, 상태·종류 값은 사람 말로 섭니다."""
    if not TSID.match(leaf):
        return _VALUES.get(leaf, leaf)
    return NAMED_IDS.get(leaf, f"{UNNAMED} ({tail_of(leaf)})")


def _leaves(value: Any) -> list[str]:
    """요청 본문의 값 하나하나입니다. 카드가 이것을 빠짐없이 적어야 합니다.

    담당의 종류(`USER`·`GUEST`)는 카드가 사람 이름으로 대신 말하므로 뺍니다."""
    if isinstance(value, dict):
        person = "type" in value and ("id" in value or "label" in value)
        return [
            leaf
            for key, each in value.items()
            if not (person and key == "type")
            for leaf in _leaves(each)
        ]
    if isinstance(value, list):
        return [leaf for each in value for leaf in _leaves(each)]
    if value is None:
        return ["없음"]
    if isinstance(value, bool):
        return ["예" if value else "아니오"]
    return [str(value)]


@pytest.mark.parametrize("name", sorted(CASES))
async def test_카드에_실제_요청의_대상과_본문_값이_빠짐없이_있다(name: str) -> None:
    args, before = CASES[name]
    card = _card(name)
    request = await _sent(name, args, before)

    body = json.loads(request.content) if request.content else {}
    # 워크스페이스는 대화의 것이라 카드에 적지 않습니다. server 가 대화 밖이면 거절합니다.
    path_ids = [
        part
        for part in request.url.path.split("/")
        if (TSID.match(part) or LABEL.match(part)) and part != WORKSPACE_ID
    ]
    missing = [_shown(leaf) for leaf in [*_leaves(body), *path_ids] if _shown(leaf) not in card]
    assert missing == []


@pytest.mark.parametrize("name", sorted(CASES))
def test_승인_카드에_id_가_보이지_않는다(name: str) -> None:
    assert ANY_TSID.search(_card(name)) is None


def test_이름을_못_읽은_id_는_일반_명사로_적는다() -> None:
    card = _card("heymoa_update_task", names={})

    assert f"{UNNAMED} ({tail_of(T)})" in card and T not in card


def test_이름을_못_읽은_두_대상은_카드에서_서로_갈린다() -> None:
    card = _card("heymoa_batch_update_tasks", names={})

    assert f"{UNNAMED} ({tail_of(T)})" in card and f"{UNNAMED} ({tail_of(T2)})" in card


def test_카드의_대상_이름은_모델_인자가_아니라_server_에서_읽은_이름이다() -> None:
    args = {"project_id": P, "task_id": T, "content": "모델이 지은 이름"}
    card = SPECS["heymoa_update_task"].card(  # type: ignore[misc]
        {**args, BEFORE: TASK_BEFORE, NAMED: NAMED_IDS}
    )

    assert card is not None and card["target"] == "출시 · 보고서 초안"


async def test_이름이_같은_두_대상은_id_끝자리로_가른다() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        tasks = [{"taskId": T, "content": "보고서"}, {"taskId": T2, "content": "보고서"}]
        return httpx.Response(200, json={"success": True, "data": {"tasks": tasks}, "error": None})

    api = AgentApi(
        httpx.AsyncClient(base_url="http://server", transport=httpx.MockTransport(handler)),
        "token",
        None,
    )
    names = await read_names({"project_id": P, "task_id": T}, None, api, context())

    assert names[T] == f"보고서 ({tail_of(T)})"


def test_이름이_없는_호출은_단계_줄이라_머리줄만_적는다() -> None:
    args, _ = CASES["heymoa_update_task"]

    assert SPECS["heymoa_update_task"].summarize(args) == "할 일 바꾸기"  # type: ignore[misc]


async def test_쓰기_결과의_사용자_한_줄은_대상_이름으로_말한다() -> None:
    args, before = CASES["heymoa_update_task"]
    result = await _result("heymoa_update_task", args, before)

    assert result.outcome == "‘보고서 초안’ 할 일을 바꿨어요."


async def test_만드는_쓰기의_사용자_한_줄은_새_내용으로_말한다() -> None:
    args, before = CASES["heymoa_create_task"]
    result = await _result("heymoa_create_task", args, before)

    assert result.outcome == "‘QA 체크리스트’ 할 일을 만들었어요."


async def _result(name: str, args: dict[str, Any], before: Any) -> ToolResult:
    def handler(request: httpx.Request) -> httpx.Response:
        data = {"data": {}, "target": {"kind": "TASK", "id": T}}
        return httpx.Response(200, json={"success": True, "data": data, "error": None})

    api = AgentApi(
        httpx.AsyncClient(base_url="http://server", transport=httpx.MockTransport(handler)),
        "token",
        None,
    )
    builder = StateGraph(ProviderState)
    builder.add_node(
        "tools",
        ToolNode([SPECS[name].build(tool_deps(heymoa=api))], messages_key=PROVIDER_MESSAGES),
    )
    builder.add_edge(START, "tools")
    state: dict[str, Any] = {
        PROVIDER_MESSAGES: [AIMessage("", tool_calls=[{"id": "c1", "name": name, "args": args}])],
        APPROVAL_IDS: {"c1": "0APPR0VAL0001"},
        BEFORES: {"c1": before},
        NAMES: {"c1": await _digest(name, args, before)},
    }
    out = await builder.compile().ainvoke(state, context=context())  # type: ignore[call-overload]
    result = ToolResult.from_artifact(out[PROVIDER_MESSAGES][-1].artifact)
    assert result is not None
    return result


@pytest.mark.parametrize("name", [name for name, (_, b) in CASES.items() if isinstance(b, list)])
async def test_일괄_카드는_항목마다_한_줄씩_적는다(name: str) -> None:
    args, _ = CASES[name]

    assert len(_structured(name)["items"]) == len(args["items"])


def test_일괄_카드는_모두_같은_변경을_바깥_줄로_올린다() -> None:
    op = SPECS["heymoa_batch_update_tasks"]
    args = {
        "items": [
            {"project_id": P, "task_id": T, "task_status": "COMPLETED"},
            {"project_id": P, "task_id": T2, "task_status": "COMPLETED"},
        ]
    }
    card = op.card({**args, BEFORE: [TASK_BEFORE, TASK_BEFORE], NAMED: NAMED_IDS})  # type: ignore[misc]

    assert card is not None
    assert card["fields"] == [{"label": "상태", "before": "진행 중", "after": "완료"}]
    assert [(each["title"], each["fields"]) for each in card["items"]] == [
        ("보고서 초안", []),
        ("다른 할 일", []),
    ]


def test_명단_교체_카드는_든_사람과_빠진_사람을_이름으로_적는다() -> None:
    card = _structured("heymoa_replace_note_participants")

    assert card["fields"] == [{"label": "참석 멤버", "added": ["김멤버"], "removed": ["이멤버"]}]


def test_메일_카드는_받는_사람_이름과_본문_전문을_적는다() -> None:
    card = _structured("heymoa_send_note_result_mail")

    assert {"label": "받는 사람(참석자 전원)", "value": "김멤버, 이멤버"} in card["fields"]
    assert card["body"] == {"label": "본문", "text": MAIL_BODY}
    assert card["warning"] == "보낸 메일은 거둘 수 없습니다"


def test_승인_한_줄은_제목과_대상이다() -> None:
    assert summary_of(_structured("heymoa_update_task")) == "할 일 바꾸기 · 출시 · 보고서 초안"
    assert summary_of(_structured("heymoa_batch_create_tasks")) == "할 일 한 번에 만들기 · 3건"


def test_대상_줄에_나온_대상은_줄에서_반복하지_않는다() -> None:
    card = _structured("heymoa_create_task")

    assert card["target"] == "출시 · QA 체크리스트"
    assert all(row.get("value") != "QA 체크리스트" for row in card["fields"])


def test_지우기_카드는_지울_내용을_적는다() -> None:
    card = _card("heymoa_delete_agenda")

    assert "지울 내용: 지울 안건 본문" in card


def test_메일은_카드에_보인_명단을_보낼_때_명단으로_싣는다() -> None:
    """그사이 참석자가 바뀌면 server 가 거절해 카드에 없던 사람에게 가지 않습니다."""
    from heymoa.infrastructure.tools.heymoa.args import MailArgs
    from heymoa.infrastructure.tools.heymoa.writes import WRITES

    op = next(op for op in WRITES if op.name == "heymoa_send_note_result_mail")
    args, before = CASES["heymoa_send_note_result_mail"]

    body = op.body(MailArgs.model_validate(args), before)
    assert body is not None
    assert body["audience"]["expectedUserIds"] == [
        U,
        "0VSER00000002",
    ]
