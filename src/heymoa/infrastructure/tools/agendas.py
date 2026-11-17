"""회의 안건을 제목의 뜻으로 찾는 도구입니다. 안건은 회의 중에는 잠정, 회의 뒤에는 확정 안건입니다."""

import logging
from collections.abc import Mapping
from typing import Any

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa.application.interfaces.agendas import FoundAgendaDto
from heymoa.application.policies.chat import RenderingLimits
from heymoa.application.services.rank_fusion import fuse_lists
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.domain.value_objects.search import NoteScopeVo
from heymoa.infrastructure.tools.card_texts import card_text
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.result import (
    ToolResult,
    failed_with,
    succeeded_with,
    unavailable_with,
)
from heymoa.infrastructure.tools.search_args import run_queries, to_note_ids, to_queries
from heymoa.infrastructure.tools.spec import ToolSpec
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["tool_specs"]

logger = logging.getLogger(__name__)

NO_QUERY = "찾을 말을 queries 에 하나 이상 넣어 다시 부릅니다."
UNAVAILABLE = "안건 검색을 지금 쓸 수 없습니다. 안건 부재가 아닙니다. 구체적인 회의가 알려져 있고 정리가 필요할 때만 meeting_summary로 읽습니다."
NOTES_UNAVAILABLE = "회의록 목록을 지금 읽지 못했습니다. 같은 호출을 반복하지 않고, 목록을 확인하지 못했다고 보고합니다."
UNKNOWN_NOTES = "그 회의록 번호가 이 대화에 없습니다. 번호를 비우면 워크스페이스 전체에서 찾습니다."
NOTHING_FOUND = "검색한 범위에서 안건을 찾지 못했습니다. 새 항목·관계·미확인 회의가 있을 때만 그 범위를 확인하고, 단서가 없으면 여기까지 보고합니다."


def build_agendas_search(deps: ToolDeps, limits: RenderingLimits) -> BaseTool:
    @tool("agendas_search", response_format="content_and_artifact")
    async def agendas_search(
        queries: list[str], runtime: ToolRuntime[AgentContext], notes: list[str] | None = None
    ) -> tuple[str, ToolResult]:
        """회의에서 다룬 안건을 제목의 뜻으로 찾습니다.

        언제 부르나: 「예산 얘기를 한 회의」처럼 주제로 회의를 찾을 때입니다. 안건 안의 결정·할 일은
        proposals_search 로, 회의의 안건별 정리는 meeting_summary 로 읽습니다.

        인자:
        - queries: 찾을 말 1~3개. 뜻이 같은 다른 표현을 같이 넣습니다. 예: ["출시 일정", "런칭 날짜"]
        - notes: 이 회의들 안에서만 찾을 때의 회의록 번호. 비우면 워크스페이스 전체입니다.

        결과 읽기: 회의 머리 `## [N2] 제목` 아래 `- 안건 제목` 줄입니다.
        """
        asked = to_queries(queries)
        if not asked:
            return failed_with(NO_QUERY)
        if deps.agendas is None:
            return unavailable_with(UNAVAILABLE)
        context = runtime.context
        try:
            allowed = await context.sources.workspace_notes(context.turn.workspace_id)
        except ContextUnavailableError as error:
            logger.warning("회의록 목록을 읽지 못했습니다: %s", type(error).__name__)
            return failed_with(NOTES_UNAVAILABLE)
        chosen = to_note_ids(notes, allowed, context.references)
        if chosen is None:
            return failed_with(UNKNOWN_NOTES)
        scope = NoteScopeVo(chosen or allowed.note_ids)
        agendas = deps.agendas
        per_query, partial = await run_queries(
            asked,
            lambda query: context.read(agendas.find_similar(scope, query, limits.search_hits)),
        )
        found: list[FoundAgendaDto] = fuse_lists(per_query)[: limits.search_hits]
        if not found:
            return succeeded_with("", found=0, notice=f"{partial} {NOTHING_FOUND}".strip())
        titles = {brief.note_id: brief.title for brief in allowed.notes}
        return succeeded_with(
            _render_found(found, titles, context), found=len(found), notice=partial
        )

    return agendas_search


def _render_found(
    found: list[FoundAgendaDto], titles: dict[str, str], context: AgentContext
) -> str:
    by_note: dict[str, list[str]] = {}
    for each in found:
        by_note.setdefault(each.note_id, []).append(each.title)
    context.read_notes.update({n: titles.get(n, "") for n in by_note})
    return "\n\n".join(
        f"## [{context.references.notes.label_of(n)}] {titles.get(n, '')}\n"
        + "\n".join(f"- {t}" for t in items)
        for n, items in by_note.items()
    )


def _summarize_search(args: Mapping[str, Any]) -> str:
    asked = to_queries(args.get("queries"))
    return (
        f'{card_text("code/chat/card/agenda-search", "안건 찾기")} · "{" / ".join(asked)}"'
        if asked
        else card_text("code/chat/card/agenda-search", "안건 찾기")
    )


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    def build(deps: ToolDeps) -> BaseTool:
        return build_agendas_search(deps, limits)

    return (
        ToolSpec(
            name="agendas.search",
            bundle="agendas.search",
            kind="read",
            credential=None,
            build=build,
            max_chars=limits.tool_result_chars,
            summarize=_summarize_search,
        ),
    )
