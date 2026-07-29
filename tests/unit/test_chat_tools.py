"""도구 레지스트리와 바인딩 필터.

**이 파일에서 가장 값이 나가는 건 "모델이 워크스페이스를 못 정한다"입니다.**
도구 인자가 되는 순간 모델이 남의 워크스페이스를 찍을 수 있습니다.
"""

from typing import Any

import httpx
import pytest
from langchain_openai import ChatOpenAI

from heymoa_ai.chat.adapters.profiles import PROFILES
from heymoa_ai.chat.adapters.server.client import HttpContextClient
from heymoa_ai.chat.adapters.tools.registry import (
    EXTERNAL_PROVIDERS,
    MODEL_NAME_PATTERN,
    PROVIDERS,
    TOOLS,
    WRITE_TOOLS,
    ToolSpec,
    clamp,
    contract_name,
    tools_for,
)
from heymoa_ai.chat.adapters.tools.types import ChatDeps
from heymoa_ai.platform.db.embeddings import PgEmbeddingStore

WORKSPACE_BODY: dict[str, Any] = {
    "success": True,
    "data": {
        "notes": [
            {
                "noteId": "0NOTE00000001",
                "title": "스프린트 회의",
                "meetingStatus": "ENDED",
                "createdAt": "2026-07-22T00:00:00Z",
                "hasAnalysis": True,
            }
        ]
    },
    "error": None,
}


class _FakeEmbeddings:
    async def aembed_query(self, text: str) -> list[float]:
        return [0.1] * 1536


def _route(request: httpx.Request) -> httpx.Response:
    return httpx.Response(200, json=WORKSPACE_BODY)


def _deps(handler: Any = _route) -> ChatDeps:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler), base_url="http://server")
    return ChatDeps(
        context_client=HttpContextClient(http, token="t"),  # noqa: S106 — 테스트용 더미입니다
        embeddings=_FakeEmbeddings(),
        # 이 파일은 DB를 안 칩니다 — 바인딩 스키마만 봅니다.
        store=PgEmbeddingStore(None),  # type: ignore[arg-type]
    )


def _model_sees() -> dict[str, Any]:
    """**모델에게 실제로 나가는 JSON**을 돌려줍니다. 우리 타입이 아니라 provider가 보는 것입니다."""
    bound = ChatOpenAI(model="gpt-5", api_key="x").bind_tools(tools_for(_deps(), {}, PROVIDERS))
    tools: list[dict[str, Any]] = bound.kwargs["tools"]  # type: ignore[attr-defined]
    return {t["function"]["name"]: t["function"]["parameters"] for t in tools}


# ── 모델이 워크스페이스를 못 정합니다 ─────────────────────────────────


@pytest.mark.parametrize("name", ["notes_list", "transcripts_search"])
def test_모델은_workspace_id를_못_정한다(name: str) -> None:
    """**도구 인자가 되는 순간 모델이 남의 워크스페이스를 찍을 수 있습니다.**

    `runtime: ToolRuntime[ChatContext]` 인자는 `tool_call_schema`에서 빠집니다.
    여기서 보는 건 실제로 provider에게 나가는 JSON입니다 — 우리 타입이 아니라.
    """
    schemas = _model_sees()

    fields = set(schemas[name].get("properties", {}))
    assert "workspace_id" not in fields
    assert "workspaceId" not in fields
    assert "runtime" not in fields, "runtime이 새면 모델이 컨텍스트를 통째로 조작합니다"


def test_notes_read만_note_id를_인자로_받는다() -> None:
    """목록·검색 결과에서 골라야 해서 이건 모델이 정합니다. 경계는 server가 겁니다."""
    schemas = _model_sees()

    assert set(schemas["notes_read"]["properties"]) == {"note_id"}
    assert "note_id" not in schemas["notes_list"].get("properties", {})


# ── 바인딩 필터 ───────────────────────────────────────────────────────


def test_연동이_없으면_내부_도구_셋만_보인다() -> None:
    """외부 도구는 `credential`이 있어서 `toolCredentials`가 비면 안 보입니다."""
    assert {t.name for t in tools_for(_deps(), {}, PROVIDERS)} == {
        "notes_list",
        "notes_read",
        "transcripts_search",
    }


def test_연동_안_된_provider의_도구는_안_보인다() -> None:
    """없는 도구를 부르고 실패하는 것보다 아예 안 보이는 게 낫습니다."""
    linear = ToolSpec(
        name="linear.search",
        kind="read",
        credential="linear",
        build=lambda d: object(),  # type: ignore[arg-type,return-value]
    )

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("heymoa_ai.chat.adapters.tools.registry.TOOLS", (*TOOLS, linear))
        without = {t.name for t in tools_for(_deps(), {}, PROVIDERS)}

    assert "linear.search" not in without


def test_연동된_provider의_도구는_보인다() -> None:
    """**반환 목록을 봐야 합니다.** `build`가 불렸는지만 보면, 전부 만든 뒤 버리는 구현에서도
    초록입니다 — 그러면 연동된 도구가 영영 안 보이는데 아무도 모릅니다."""

    class _Fake:
        name = "linear_search"

    linear = ToolSpec(
        name="linear.search",
        kind="read",
        credential="linear",
        build=lambda deps: _Fake(),  # type: ignore[arg-type,return-value]
    )

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr("heymoa_ai.chat.adapters.tools.registry.TOOLS", (*TOOLS, linear))
        names = {t.name for t in tools_for(_deps(), {"linear": "token"}, PROVIDERS)}

    assert "linear_search" in names


def test_note_profile은_내부_검색을_안_쓴다() -> None:
    """그 노트를 이미 통째로 갖고 있어서 검색이 컨텍스트를 중복시킵니다. 기획의 "즉답"입니다."""
    assert not PROFILES["note"].tools & {"notes", "transcripts"}


def test_note_profile도_외부_연동은_쓴다() -> None:
    """**이슈 생성은 컨텍스트와 무관합니다** (APP-291).

    중복 걱정은 검색에만 해당하는데 `tools`가 provider 단위라 Linear·GitHub까지 같이
    빠져 있었습니다. 노트 개인 챗봇에서 이슈를 못 만들던 원인입니다.
    """
    assert {"linear", "github"} <= PROFILES["note"].tools


def test_외부_연동_집합을_레지스트리에서_유도한다() -> None:
    """**손으로 나열하면 다음 연동이 조용히 빠집니다.** 자격이 필요한 것이 곧 외부입니다."""
    assert EXTERNAL_PROVIDERS == {s.provider for s in TOOLS if s.credential is not None}
    assert not EXTERNAL_PROVIDERS & {"notes", "transcripts"}


def test_다른_profile은_그대로다() -> None:
    assert PROFILES["workspace"].tools
    assert PROFILES["meeting"].tools


def test_profile의_provider가_실재하는_것뿐이다() -> None:
    """**오타 하나로 그 provider의 도구가 통째로 사라집니다.** 불리언일 때는 없던 위험입니다."""
    for key, profile in PROFILES.items():
        unknown = profile.tools - PROVIDERS
        assert not unknown, f"{key} profile이 없는 provider를 가리킵니다: {unknown}"


def test_쓰기_도구는_외부_provider_것뿐이다() -> None:
    """**내부 도구는 전부 read여야 합니다.** 우리 DB를 고치는 도구가 생기면 승인 게이트를
    다시 봐야 합니다 — 지금은 외부에 무언가를 만드는 것만 승인 대상입니다."""
    assert WRITE_TOOLS == {
        "linear_create_issue",
        "linear_update_issue",
        "github_create_issue",
    }
    assert {s.kind for s in TOOLS if s.credential is None} == {"read"}


def test_모델에게_보이는_이름이_provider_규칙을_지킨다() -> None:
    """**OpenAI가 도구 이름에 점을 거절합니다.**

    `notes.list`를 그대로 바인딩하면 첫 요청이 400으로 죽습니다. 가짜 모델은 이름을
    검증하지 않아서 이 버그는 **실제 provider에 붙는 순간에만** 드러납니다 —
    실제로 그렇게 발견했습니다.
    """
    for name in _model_sees():
        assert MODEL_NAME_PATTERN.match(name), f"provider가 거절하는 이름입니다: {name}"


def test_계약_이름과_모델_이름이_짝을_이룬다() -> None:
    """SSE 이벤트에는 계약 이름(점)이, 모델에게는 밑줄 이름이 갑니다."""
    assert contract_name("linear_create_issue") == "linear.create_issue"
    assert {s.model_name for s in TOOLS if s.credential is None} == set(_model_sees())
    # 모델이 지어낸 이름은 그대로 돌려줍니다 — 이벤트가 터지면 안 됩니다.
    assert contract_name("모르는도구") == "모르는도구"


def test_모든_도구의_실제_이름이_선언과_같다() -> None:
    """**여기가 어긋나면 쓰기 도구가 승인 없이 실행됩니다.**

    승인 게이트는 tool_call의 `name`을 `WRITE_TOOLS`(=`ToolSpec.model_name`)와 대조합니다.
    그런데 실제 이름을 정하는 건 `@tool("…")` 데코레이터라, 둘이 갈라지면 게이트가
    조용히 통과합니다 — provider 규칙(`^[a-zA-Z0-9_-]+$`)은 지켜도 이름이 다르면 그렇습니다.

    외부 도구까지 포함해 **전부** 봅니다. 자격을 다 주고 바인딩합니다.
    """
    credentials = {spec.credential: "t" for spec in TOOLS if spec.credential}
    built = {tool.name for tool in tools_for(_deps(), credentials, PROVIDERS)}

    assert built == {spec.model_name for spec in TOOLS}
    assert WRITE_TOOLS <= built, "승인 게이트가 대조할 이름이 실제로 바인딩되지 않았습니다"
    for name in built:
        assert MODEL_NAME_PATTERN.match(name), f"provider가 거절하는 이름입니다: {name}"


def test_모델이_읽는_설명에_점_이름이_없다() -> None:
    """**docstring이 도구를 점 이름(`notes.read`)으로 안내하면** 모델이 그걸 부르는데,
    바인딩된 이름은 밑줄(`notes_read`)이라 `ToolNode`가 실행하지 않습니다. 설명은
    provider가 받는 이름과 같아야 합니다."""
    for tool in tools_for(_deps(), {"linear": "t", "github": "t"}, PROVIDERS):
        text = f"{tool.description}"
        for dotted in ("notes.list", "notes.read", "transcripts.search"):
            assert dotted not in text, f"{tool.name} 설명이 점 이름 {dotted}를 안내합니다"


# ── 결과 상한 ─────────────────────────────────────────────────────────


def test_상한을_넘으면_행_단위로_자른다() -> None:
    """**글자 수로 자르면 id를 품은 행이 반토막 납니다.**

    `- App (APP) · id: abc123`이 `- App (APP) · id: ab`가 되면 모델이 다음 도구
    호출에 쓸 id를 잃고, 그걸로 이슈를 만들면 Linear가 거절합니다.
    """
    lines = [f"- 팀{i} (T{i}) · id: {'x' * 30}{i}" for i in range(200)]

    clamped = clamp("linear_list_teams", "\n".join(lines))

    kept = [line for line in clamped.splitlines() if line.startswith("- ")]
    assert kept, "전부 잘렸습니다"
    assert len(kept) < len(lines), "안 잘렸습니다"
    for line in kept:
        assert line in lines, f"행이 반토막 났습니다: {line!r}"


def test_상한_안이면_그대로_둔다() -> None:
    text = "- 팀 하나 · id: abc"

    assert clamp("linear_list_teams", text) == text


def test_잘리면_잘렸다고_말한다() -> None:
    """모델이 "이게 전부다"라고 믿으면 없는 것을 없다고 단정합니다."""
    clamped = clamp("linear_list_teams", "\n".join(["x" * 100] * 200))

    assert "앞부분만" in clamped


def test_모르는_도구_이름은_안_자른다() -> None:
    """모델이 지어낸 이름은 실행되지 않아서 결과가 없습니다."""
    text = "y" * 50000

    assert clamp("지어낸_도구", text) == text


def test_모든_도구에_상한이_있다() -> None:
    """**`notes_read`만 8000자를 걸고 나머지는 무제한이었습니다.**

    도구 결과는 checkpoint에 남아 그 chat의 모든 후속 턴 프롬프트에 계속 실립니다.
    """
    for spec in TOOLS:
        assert spec.max_chars > 0, f"{spec.name}에 상한이 없습니다"


def test_한_행이_상한을_넘으면_그_행을_글자로_자른다() -> None:
    """**줄바꿈 없는 전사가 그렇습니다.**

    행 단위로만 자르면 결과가 통째로 사라져서 도구를 부른 의미가 없어집니다.
    """
    one_line = "가" * 50000

    clamped = clamp("notes_read", one_line)

    assert clamped.startswith("가"), f"결과가 통째로 사라졌습니다: {clamped!r}"
    assert len(clamped) < len(one_line)
    assert "앞부분만" in clamped
