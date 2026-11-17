"""웹 검색 도구(`web_search`, 계약 이름 `web.search`). 오케스트레이터가 직접 부르는 읽기 도구입니다.

문(`web_gate`)이 열려야 게이트웨이를 부릅니다. 결과는 출처마다 한 줄(제목·URL·발췌)이고, 출처는 검색 제공자의
주석에서만 옵니다. 연동 없이 쓰는 내부 도구라 `credential` 이 없습니다.
"""

import logging
from collections.abc import Mapping, Sequence
from typing import Any

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa.application.interfaces.web_search import WebSearchUnavailableError, WebSource
from heymoa.application.policies.chat import WEB_BUNDLE, RenderingLimits
from heymoa.application.services.chat.web_gate import WebRefusal, check_web_search
from heymoa.application.services.failure_sites import failure_where
from heymoa.infrastructure.rendering.data_tags import neutralize
from heymoa.infrastructure.server.agent_api import AgentApi, AgentApiError
from heymoa.infrastructure.tools.card_texts import card_text
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.result import (
    ToolResult,
    failed_with,
    succeeded_with,
    unavailable_with,
)
from heymoa.infrastructure.tools.spec import ToolSpec, to_one_line
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["REFUSALS", "summarize_search", "tool_specs"]

logger = logging.getLogger(__name__)

REFUSALS: Mapping[WebRefusal, str] = {
    WebRefusal.CLOSED: "이번 질문에는 웹을 열 수 없습니다. 다시 부르지 말고 회의 근거로 답합니다.",
    WebRefusal.LIMIT: "이번 질문의 웹 검색 한도에 닿았습니다. 이미 찾은 것으로 답합니다.",
    WebRefusal.TOO_LONG: "검색어가 너무 깁니다. 회의 문장을 옮기지 말고 일반 낱말 몇 개로 다시 씁니다.",
    WebRefusal.REFERENCE: "검색어에 이 대화의 내부 번호가 있습니다. 번호를 빼고 일반 낱말로 다시 씁니다.",
    WebRefusal.PARTICIPANT: "검색어에 회의 참여자 이름이 있습니다. 사람 이름을 빼고 일반 낱말로 다시 씁니다.",
}
"""모델에게만 가는 문장입니다. 걸린 까닭과 다시 쓰는 법을 말합니다."""

UNAVAILABLE = "웹 검색을 이 환경에서 쓸 수 없습니다. 회의 근거로 답합니다."
FAILED = (
    "웹 검색이 실패했습니다. 다시 부르지 말고, 웹 검색이 실패해 회의 근거로만 답한다고 밝힙니다."
)
PARTICIPANTS_UNREADABLE = "검색어를 확인할 회의 참여자·멤버·손님을 지금 읽지 못해 보내지 않았습니다. 회의 근거로 답합니다."
NO_QUERY = "찾을 말을 query 에 넣어 다시 부릅니다."
NOTHING_FOUND = "웹에서 출처를 찾지 못했습니다. 회의와 웹에서 모두 확인하지 못했다고 밝힙니다."


def build_web_search(deps: ToolDeps, limits: RenderingLimits) -> BaseTool:
    @tool("web_search", response_format="content_and_artifact")
    async def web_search(
        query: str, reason: str, runtime: ToolRuntime[AgentContext]
    ) -> tuple[str, ToolResult]:
        """회의 밖 사실(외부 도구·버전·표준·공개 문서)을 웹에서 한 번 찾아 출처와 발췌를 돌려줍니다.

        언제 부르나: 둘뿐입니다. 사용자가 이번 질문에서 웹·인터넷 검색을 직접 요구했을 때(reason="user_request"),
        또는 이번 턴의 탐색 보고가 못 찾았고 더 찾을 곳도 없다고 했을 때(reason="not_in_meetings")입니다.
        회의에서 무엇을 정했는지는 웹으로 찾지 않습니다.

        인자:
        - query: 일반 낱말로 쓴 검색어 하나. 회의 원문·사람 이름·회사 내부 이름·대화의 번호(N1 같은 것)를
          싣지 않습니다. 제품 이름과 버전은 실어도 됩니다.
          예: "LangGraph 최신 버전"
        - reason: "user_request" 또는 "not_in_meetings"

        결과 읽기: 출처마다 `- [제목](URL) 발췌` 한 줄입니다. 답에서 웹 사실 뒤에 그 줄의 [제목](URL)을 붙이고,
        회의에서 확인한 것과 나눠 씁니다.
        """
        asked = " ".join(query.split())
        if not asked:
            return failed_with(NO_QUERY)
        if deps.web is None or deps.web_policy is None:
            return unavailable_with(UNAVAILABLE)
        context = runtime.context
        participants = await _participants(context, deps.heymoa)
        if participants is None:
            context.metrics.count_web_blocked()
            return failed_with(PARTICIPANTS_UNREADABLE)
        refusal = check_web_search(
            asked,
            reason,
            spec=deps.web_policy,
            unfound=context.unfound,
            sent=len(context.web_queries),
            references=context.references,
            participants=participants,
        )
        if refusal is not None:
            context.metrics.count_web_blocked()
            return failed_with(REFUSALS[refusal])
        context.web_queries.append(asked)
        try:
            found = await deps.web.search(asked)
        except WebSearchUnavailableError as error:
            logger.warning("웹 검색이 실패했습니다: code=%s %s", error, failure_where(error))
            return failed_with(FAILED)
        context.metrics.record_web_search(found.cost)
        if not found.sources:
            return succeeded_with("", found=0, notice=NOTHING_FOUND)
        return succeeded_with(
            _render(found.sources, limits.tool_result_chars), found=len(found.sources)
        )

    return web_search


async def _participants(context: AgentContext, api: AgentApi | None) -> list[str] | None:
    """검색어에 실으면 안 되는 사람 이름입니다. 이번 턴 범위 회의의 참여자, 워크스페이스 멤버와 손님입니다.

    하나라도 못 읽으면 `None` 이고, 그때는 보내지 않습니다. 회의 없는 대화도 멤버·손님 이름은 막습니다.
    """
    if api is None:
        return None
    turn = context.turn
    try:
        names: set[str] = set()
        for note_id in turn.note_ids:
            note = await context.read(
                api.read("/internal/v1/notes/{note_id}", turn, {"note_id": note_id})
            )
            participants = _names(note, "participants", "name")
            if participants is None:
                return None
            names.update(participants)
        members = await context.read(
            api.read("/internal/v1/workspaces/{workspace_id}/members", turn)
        )
        member_names = _names(members, "members", "name")
        if member_names is None:
            logger.warning("웹 검색어를 확인할 멤버 응답 모양이 다르거나 잘렸습니다")
            return None
        guests = await context.read(api.read("/internal/v1/workspaces/{workspace_id}/guests", turn))
    except AgentApiError as error:
        logger.warning("웹 검색어를 확인할 사람 이름을 못 읽었습니다: %s", failure_where(error))
        return None
    guest_names = _names(guests, "guests", "displayName")
    if guest_names is None:
        logger.warning("웹 검색어를 확인할 손님 응답 모양이 다르거나 잘렸습니다")
        return None
    return sorted(names | member_names | guest_names)


def _names(data: Any, rows: str, field: str) -> set[str] | None:
    """목록의 이름입니다. 모양이 다르거나 목록이 잘렸으면(`hasMore`) `None` 입니다 — 빠진 이름이 새지 않게 합니다.

    server 의 에이전트 멤버·손님 경로는 쪽을 나누지 않고 전건을 줍니다(`hasMore` 는 늘 false).
    """
    if not isinstance(data, Mapping) or data.get("hasMore") is True:
        return None
    found = data.get(rows)
    if not isinstance(found, list):
        return None
    names: set[str] = set()
    for row in found:
        if not isinstance(row, Mapping) or not isinstance(row.get(field), str):
            return None
        if row[field].strip():
            names.add(row[field])
    return names


def _render(sources: Sequence[WebSource], chars: int) -> str:
    """출처마다 한 줄입니다. 발췌 하나가 결과 예산을 다 먹지 않게 나눠 자릅니다."""
    excerpt_chars = max(chars // len(sources), 1)
    return "\n".join(
        f"- [{_plain(each.title)}]({each.url}) {_plain(each.excerpt)[:excerpt_chars]}"
        for each in sources
    )


def _plain(text: str) -> str:
    """한 줄로 펴고 태그·마크다운 링크로 읽히는 글자를 비슷한 글자로 바꿉니다. 출처 글이 링크를 끊거나 가짜 링크를
    만들지 못합니다(주소 쪽은 `GatewayWebSearch` 가 인코딩합니다)."""
    return neutralize(" ".join(text.split())).translate(_BRACKETS)


_BRACKETS = str.maketrans({"[": "［", "]": "］", "(": "（", ")": "）"})


def summarize_search(args: Mapping[str, Any]) -> str:
    """단계 카드 한 줄입니다. 끝나면 카드가 건수를 붙입니다(「웹 검색 · 「검색어」 · 3건」)."""
    query = to_one_line(args.get("query"))
    return (
        f"{card_text('code/chat/card/web-search', '웹 검색')} · 「{query}」"
        if query
        else card_text("code/chat/card/web-search", "웹 검색")
    )


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    def build(deps: ToolDeps) -> BaseTool:
        return build_web_search(deps, limits)

    return (
        ToolSpec(
            name=WEB_BUNDLE,
            bundle=WEB_BUNDLE,
            kind="read",
            credential=None,
            build=build,
            max_chars=limits.tool_result_chars,
            summarize=summarize_search,
        ),
    )
