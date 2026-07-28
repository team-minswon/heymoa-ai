"""SSE 이벤트가 계약(`asyncapi-web-server.yml`)과 같은가.

**OpenAPI는 스트림 이벤트를 표현하지 못해서 schemathesis가 SSE를 못 봅니다.** 그래서
wire 모델이 계약 준수의 유일한 강제 지점이고, 이 파일이 그 모델을 계약 원본과 맞춥니다.

계약의 원본은 `../docs`의 `origin/main`입니다. 워킹 트리는 남의 브랜치일 수 있어서 안 읽습니다.
"""

import os.path
import subprocess
from dataclasses import fields
from typing import Any, get_args

import pytest
import yaml

from heymoa_ai.domain.entities.chat import ChatTurnEvent
from heymoa_ai.presentation.mappers.chat_events import to_wire, wire_name
from heymoa_ai.presentation.schemas.chat_events import AnyChatEvent, ChatEventWire

CONTRACT = "develop/MVP1/contracts/asyncapi-web-server.yml"
DOCS_REPO = "../docs"

CHAT_EVENTS = {
    "message_start",
    "token",
    "tool_call_start",
    "tool_approval_request",
    "tool_approval_resolved",
    "tool_call_result",
    "message_end",
    "error",
}
"""채팅 스트림이 흘리는 것만 봅니다. 계약에는 전사 WebSocket 메시지도 함께 있습니다."""


def _contract_messages() -> dict[str, dict[str, Any]]:
    """계약의 메시지를 `event 이름 → 정의`로 풉니다."""
    if not os.path.isdir(DOCS_REPO):
        pytest.skip(f"{DOCS_REPO}가 없다. CI에서는 이 레포만 체크아웃한다")
    result = subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
        ["git", "-C", DOCS_REPO, "show", f"origin/main:{CONTRACT}"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        pytest.fail(f"git show origin/main:{CONTRACT} 실패: {result.stderr.strip()}")
    messages = yaml.safe_load(result.stdout)["components"]["messages"]
    named = {m["name"]: m for m in messages.values() if "name" in m}
    return {name: spec for name, spec in named.items() if name in CHAT_EVENTS}


def _ours() -> dict[str, type[AnyChatEvent]]:
    return {wire.model_fields["event"].default: wire for wire in ChatEventWire}


def test_계약의_채팅_이벤트를_전부_구현했다() -> None:
    """계약에 있는데 우리가 안 내보내면 web이 기다리다 못 받습니다."""
    assert set(_contract_messages()) == set(_ours())


def test_계약에_없는_이벤트를_내보내지_않는다() -> None:
    """계약에 없는 이벤트는 web이 무시하므로, 그걸로 뭔가를 알린다고 믿으면 안 됩니다."""
    assert set(_ours()) <= CHAT_EVENTS


@pytest.mark.parametrize("event_name", sorted(CHAT_EVENTS))
def test_이벤트의_필드가_계약과_같다(event_name: str) -> None:
    """`event`는 SSE 프레임의 이름 줄로 나가서 payload에 없습니다."""
    spec = _contract_messages().get(event_name)
    if spec is None:
        pytest.skip(f"{event_name}이 계약에 없다")
    contracted = set(spec["payload"]["properties"])
    ours = set(_ours()[event_name].model_fields) - {"event"}

    assert ours == contracted


@pytest.mark.parametrize("event_name", sorted(CHAT_EVENTS))
def test_계약이_optional로_둔_필드는_우리도_optional이다(event_name: str) -> None:
    """필수로 좁히면 계약상 유효한 응답을 우리가 만들지 못합니다."""
    spec = _contract_messages().get(event_name)
    if spec is None:
        pytest.skip(f"{event_name}이 계약에 없다")
    required = set(spec["payload"].get("required", []))
    ours = _ours()[event_name].model_fields

    optional = {name for name, f in ours.items() if not f.is_required() and name != "event"}
    assert optional == set(spec["payload"]["properties"]) - required


def test_도메인_이벤트마다_wire_짝이_있다() -> None:
    """**이 테스트가 단일화를 지킵니다.**

    도메인 이벤트를 더하고 wire 모델을 안 만들면 `to_wire`가 그 이벤트를 처음 흘릴 때
    터집니다. 런타임까지 안 드러나던 것을 여기서 잡습니다.
    """
    paired = {wire.source for wire in ChatEventWire}

    assert set(get_args(ChatTurnEvent)) == paired


@pytest.mark.parametrize("wire", ChatEventWire, ids=lambda w: w.__name__)
def test_wire_필드가_도메인_필드와_짝이_맞는다(wire: type[AnyChatEvent]) -> None:
    """이름이 갈라지면 `to_wire`가 만들 때 터집니다. 그 전에 여기서 잡습니다."""
    domain = {wire_name(f.name) for f in fields(wire.source)}

    assert set(wire.model_fields) - {"event"} == domain


def test_매퍼가_여덟_이벤트를_전부_옮긴다() -> None:
    """짝만 맞는 게 아니라 실제로 변환이 되는지 봅니다."""
    samples: list[Any] = [
        source(**{f.name: _sample(f.type) for f in fields(source)})
        for source in (wire.source for wire in ChatEventWire)
    ]

    assert {to_wire(event).event for event in samples} == CHAT_EVENTS


def _sample(annotation: Any) -> Any:
    """필드 하나를 채울 최소값입니다. 계약이 Literal로 좁힌 것만 따로 봅니다."""
    text = str(annotation)
    if "success" in text:
        return "success"
    if "APPROVED" in text:
        return "APPROVED"
    return "x"
