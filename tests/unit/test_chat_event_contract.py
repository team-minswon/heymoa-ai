"""SSE 이벤트가 계약(`asyncapi-web-server.yml`)과 같은지 봅니다.

**OpenAPI는 스트림 이벤트를 표현하지 못해서 schemathesis가 SSE를 못 봅니다.** 그래서
wire 모델이 계약 준수의 유일한 강제 지점이고, 이 파일이 그 모델을 계약 원본과 맞춥니다.

계약의 원본은 `../docs`의 `origin/main`입니다. 워킹 트리는 남의 브랜치일 수 있어서 안 읽습니다.

**어느 이벤트가 채팅 것인지도 계약이 정합니다.** `agentChatStream` 채널이 나열한 것만 봅니다 —
목록을 여기 적으면 계약에 이벤트가 늘어도 이 파일이 모르고 지나갑니다 (PR #66 리뷰 1회차 P2).

`../docs`가 없으면 계약을 읽는 검사는 건너뜁니다. **CI가 이 레포만 체크아웃해서 거기서는
안 돕니다** — 짝 맞추기와 필드 대조는 계약 없이도 도니까 CI에서 살아 있고, 계약 원본과의
대조만 로컬·개발자 기계에서 돕니다 (APP-277).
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

CHANNEL = "agentChatStream"
"""채팅 스트림 채널입니다. 계약에는 전사 WebSocket 메시지도 함께 있어서 이 채널로 거릅니다."""


def _contract() -> dict[str, Any]:
    if not os.path.isdir(DOCS_REPO):
        pytest.skip(f"{DOCS_REPO}가 없다. CI에서는 이 레포만 체크아웃한다 (APP-277)")
    result = subprocess.run(  # noqa: S603 — 인자가 전부 이 파일의 상수입니다
        ["git", "-C", DOCS_REPO, "show", f"origin/main:{CONTRACT}"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        pytest.fail(
            f"git show origin/main:{CONTRACT} 실패 (파일명이 또 바뀌었나): {result.stderr.strip()}"
        )
    loaded: dict[str, Any] = yaml.safe_load(result.stdout)
    return loaded


def _contract_messages() -> dict[str, dict[str, Any]]:
    """`agentChatStream` 채널이 나르는 메시지를 `event 이름 → 정의`로 풉니다.

    채널은 `$ref`로 가리키기만 해서 `components.messages`에서 실제 정의를 찾아옵니다.
    """
    contract = _contract()
    components = contract["components"]["messages"]
    refs = contract["channels"][CHANNEL]["messages"].values()
    keys = [str(ref["$ref"]).rsplit("/", 1)[-1] for ref in refs]
    return {components[key]["name"]: components[key] for key in keys}


def _ours() -> dict[str, type[AnyChatEvent]]:
    return {wire.model_fields["event"].default: wire for wire in ChatEventWire}


def test_계약의_채팅_이벤트를_전부_구현했다() -> None:
    """계약에 있는데 우리가 안 내보내면 web이 기다리다 못 받습니다."""
    assert set(_contract_messages()) == set(_ours())


def test_계약에_없는_이벤트를_내보내지_않는다() -> None:
    """계약에 없는 이벤트는 web이 무시하므로, 그걸로 뭔가를 알린다고 믿으면 안 됩니다."""
    assert set(_ours()) <= set(_contract_messages())


def test_이벤트의_필드가_계약과_같다() -> None:
    """`event`는 SSE 프레임의 이름 줄로 나가서 payload에 없습니다."""
    ours = _ours()
    mismatched = {
        name: (set(ours[name].model_fields) - {"event"}, set(spec["payload"]["properties"]))
        for name, spec in _contract_messages().items()
        if name in ours
        and set(ours[name].model_fields) - {"event"} != set(spec["payload"]["properties"])
    }

    assert not mismatched


def test_계약이_optional로_둔_필드는_우리도_optional이다() -> None:
    """필수로 좁히면 계약상 유효한 응답을 우리가 만들지 못합니다."""
    ours = _ours()
    mismatched = {}
    for name, spec in _contract_messages().items():
        if name not in ours:
            continue
        contracted = set(spec["payload"]["properties"]) - set(spec["payload"].get("required", []))
        loose = {
            field
            for field, info in ours[name].model_fields.items()
            if not info.is_required() and field != "event"
        }
        if loose != contracted:
            mismatched[name] = (loose, contracted)

    assert not mismatched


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

    assert {to_wire(event).event for event in samples} == set(_ours())


def _sample(annotation: Any) -> Any:
    """필드 하나를 채울 최소값입니다. 계약이 Literal로 좁힌 것만 따로 봅니다."""
    text = str(annotation)
    if "success" in text:
        return "success"
    if "APPROVED" in text:
        return "APPROVED"
    return "x"
