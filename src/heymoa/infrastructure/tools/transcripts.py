"""전사 검색 도구. 운영 전사 색인(의미·표면 두 축)을 질의 여럿으로 찾고, 찾은 조각마다 후보 줄 하나를 돌려줍니다."""

import asyncio
from collections.abc import Mapping
from typing import Any

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa.application.dto.notes import (
    LineBudget,
    NoteBrief,
    NoteSnapshot,
    SpokenLine,
    WorkspaceNotes,
)
from heymoa.application.dto.turn_events import ToolTarget
from heymoa.application.interfaces.transcript_search import RetrievedHit, TranscriptSearch
from heymoa.application.policies.chat import RenderingLimits
from heymoa.application.services.chat_references import ChatReferences
from heymoa.application.services.passages import fuse_hits, pick_lines
from heymoa.application.services.scoped_search import search_scope_first
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.domain.value_objects.search import NoteScope
from heymoa.infrastructure.observability.retrieval import record_channels
from heymoa.infrastructure.rendering import transcripts
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.result import ToolResult, failed_with, succeeded_with
from heymoa.infrastructure.tools.search_args import gather_queries, to_note_ids, to_queries
from heymoa.infrastructure.tools.spec import ToolSpec, to_one_line

__all__ = ["tool_specs"]

NO_QUERY = "찾을 말을 queries 에 하나 이상 넣어 다시 부릅니다."
UNKNOWN_NOTES = (
    "notes 에 이 턴의 목록에 없는 번호가 있습니다. 지도나 노트 목록의 N 번호를 넘기세요."
)
NOT_INDEXED = (
    "{labels} 회의는 전사 색인이 아직 없어 찾지 못했습니다. 그 회의에 그런 말이 없다는 뜻이 아닙니다. "
    "확인하지 못했다고 밝히거나 meeting_summary 로 분석을 읽습니다."
)


def build_transcripts_search(deps: ToolDeps, limits: RenderingLimits) -> BaseTool:
    budget = LineBudget(limits.search_hits, limits.found_line_chars, limits.tool_result_chars)

    @tool("transcripts_search", response_format="content_and_artifact")
    async def transcripts_search(
        queries: list[str], runtime: ToolRuntime[AgentContext], notes: list[str] | None = None
    ) -> tuple[str, ToolResult]:
        """회의 전사에서 그 말이 나온 자리를 찾아, 찾은 자리마다 후보 줄 하나를 회의마다 돌려줍니다.

        언제 부르나: 누가 무엇을 말했는지, 정확한 원문, 분석에 없는 세부를 찾을 때입니다.
        회의 전체의 결론은 meeting_summary, 결정·할 일의 최신 상태와 번복은 proposals_search 가 맞습니다.

        인자:
        - queries: 찾을 말 1~3개. 원 질문의 핵심어와, 뜻이 같은 다른 표현을 같이 넣으면 한 번에
          찾습니다. 예: ["스토어 제출일", "앱 심사 마감", "언제 올리기로"]
        - notes: 이 회의들 안에서만 찾을 때의 회의록 번호. 비우면 붙인 범위를 먼저, 모자라면
          워크스페이스 전체를 찾습니다. 예: ["N2"]

        결과 읽기: 회의 머리 `### [N2] 제목 (날짜)` 아래 `[N2 41:20] 화자: 말` 줄이 관련도 순서로 옵니다.
        긴 줄은 잘렸습니다. 같은 것에 대한 말이 여러 번이면 시각이 늦은 것이 지금 기준입니다. 0건이면 그
        말이 없다는 뜻이 아니니, 다른 표현으로 한 번 더 찾은 뒤에 없다고 답합니다. 「일부만」 안내가
        붙으면 질의나 notes 를 좁혀 다시 찾습니다.
        """
        asked = to_queries(queries)
        if not asked:
            return failed_with(NO_QUERY)
        context = runtime.context
        # 이 목록이 곧 검색 경계입니다. 여기 없는 노트는 결과에 못 나옵니다.
        allowed = await context.sources.workspace_notes(context.turn.workspace_id)
        chosen = to_note_ids(notes, allowed, context.references)
        if chosen is None:
            return failed_with(UNKNOWN_NOTES)
        per_query = await gather_queries(
            [_search(deps.search, allowed, context, chosen, each, budget.hits) for each in asked]
        )
        found = fuse_hits(per_query)[: budget.hits]
        # 어느 인출 레인이 올렸는지 개수만 남깁니다. 질의도 결과 본문도 안 싣습니다.
        record_channels(found)
        if not found:
            return succeeded_with(
                "", found=0, notice=await _nothing_found(deps.search, chosen, context.references)
            )
        return await _render(found, asked, allowed, context, budget)

    return transcripts_search


async def _search(
    search: TranscriptSearch,
    allowed: WorkspaceNotes,
    context: AgentContext,
    chosen: tuple[str, ...],
    query: str,
    want: int,
) -> list[RetrievedHit]:
    """`notes` 를 줬으면 그 회의들 안에서, 아니면 붙인 범위를 먼저 채우고 워크스페이스로 넓혀 찾습니다.

    ★ **범위는 힌트입니다.** 붙인 범위가 검색 집합을 닫으면 「옆 회의록에 답이 있는데 없다고 답하는」
    턴이 됩니다. 넓힌 것은 결과의 회의가 `read_notes` 에 서는 것으로 사용자에게 알립니다.
    """
    if chosen:
        return await search.find_similar(NoteScope(context.turn.workspace_id, chosen), query, want)
    return await search_scope_first(search, allowed, context.turn, query, want)


async def _nothing_found(
    search: TranscriptSearch, chosen: tuple[str, ...], references: ChatReferences
) -> str:
    """좁힌 회의 중 색인이 아직 없는 것이 있으면 그 사실을, 아니면 못 찾았다는 안내를 돌려줍니다."""
    if not chosen:
        return transcripts.NOTHING_FOUND
    indexed = await search.find_indexed_notes(chosen)
    unindexed = [each for each in chosen if each not in indexed]
    if not unindexed:
        return transcripts.NOTHING_FOUND
    labels = ", ".join(references.notes.label_of(each) for each in unindexed)
    return NOT_INDEXED.format(labels=labels)


async def _render(
    found: list[RetrievedHit],
    queries: list[str],
    allowed: WorkspaceNotes,
    context: AgentContext,
    budget: LineBudget,
) -> tuple[str, ToolResult]:
    """찾은 조각을 회의마다 묶어 그 회의 전사의 줄로 되짚습니다. 관련도가 높은 회의가 앞에 섭니다."""
    by_note: dict[str, list[RetrievedHit]] = {}
    for each in found:
        by_note.setdefault(each.hit.note_id, []).append(each)
    snapshots = await asyncio.gather(*(_read_note(context, note_id) for note_id in by_note))
    picked, omitted = pick_lines(
        [
            (snapshot.lines if snapshot is not None else (), [each.hit for each in hits])
            for hits, snapshot in zip(by_note.values(), snapshots, strict=True)
        ],
        queries,
        budget,
    )
    briefs = {brief.note_id: brief for brief in allowed.notes}
    groups: list[tuple[NoteBrief, list[SpokenLine]]] = []
    for note_id, lines in zip(by_note, picked, strict=True):
        context.read_notes[note_id] = briefs[note_id].title
        if lines:
            groups.append((briefs[note_id], lines))
    notice = transcripts.LINES_FOUND
    if omitted:
        notice = f"{notice} {transcripts.LINES_OMITTED.format(count=omitted)}"
    return succeeded_with(
        transcripts.found_lines(groups, context.references), found=len(found), notice=notice
    )


async def _read_note(context: AgentContext, note_id: str) -> NoteSnapshot | None:
    """찾은 회의의 전사입니다. 못 읽으면 조각 본문만으로 싣습니다 — 찾은 근거는 버리지 않습니다."""
    try:
        return await context.sources.note(note_id)
    except ContextUnavailableError:
        return None


def summarize_search(args: Mapping[str, Any]) -> str:
    """★ **시제를 안 씁니다.** 이 한 줄은 도는 동안과 끝난 뒤 **양쪽에서** 그대로 서 있습니다
    (`tool_call_result` 는 조회 결과 본문을 안 싣습니다). 「…하는 중」이면 체크 표시가 붙은
    완료된 줄에 「검색 중」이 남습니다. 도는지 끝났는지는 web 의 빛과 점이 말합니다."""
    asked = to_queries(args.get("queries"))
    return f'전사 검색 · "{" / ".join(asked)}"' if asked else "전사 검색"


def target_search(args: Mapping[str, Any], references: ChatReferences) -> ToolTarget | None:
    asked = to_queries(args.get("queries"))
    return ToolTarget(kind="query", title=to_one_line(asked[0])) if asked else None


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    def build(deps: ToolDeps) -> BaseTool:
        return build_transcripts_search(deps, limits)

    return (
        ToolSpec(
            name="transcripts.search",
            bundle="transcripts.search",
            kind="read",
            credential=None,
            build=build,
            max_chars=limits.tool_result_chars,
            summarize=summarize_search,
            target=target_search,
        ),
    )
