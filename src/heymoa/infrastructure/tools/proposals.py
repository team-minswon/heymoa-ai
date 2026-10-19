"""명제 도구 둘. 회의 중에 정리된 결정·할 일·이슈를 뜻으로 찾고(`proposals_search`), 하나를 골라 판 이력과
인용 발화 앞뒤 전사를 읽습니다(`proposal_open`).

찾는 것은 우리 명제 색인이고, 상태·판·내용은 server 의 명제 변경 피드가 정본이라 결과는 피드로 다시 읽어 싣습니다.
연동 없이 쓰는 내부 도구라 `credential` 이 없습니다.
"""

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa.application.dto.notes import (
    NoteProposalDto,
    NoteProposalsDto,
    SpokenLineDto,
    WorkspaceNotesDto,
)
from heymoa.application.dto.turn_events import ToolTarget
from heymoa.application.interfaces.proposal_search import FoundProposalDto
from heymoa.application.policies.chat import RenderingLimits
from heymoa.application.services.chat.chat_references import ChatReferences, ProposalHandle
from heymoa.application.services.failure_sites import failure_where
from heymoa.application.services.rank_fusion import fuse_lists
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.domain.value_objects.search import NoteScopeVo
from heymoa.infrastructure.rendering import proposals
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.result import (
    ToolResult,
    failed_with,
    succeeded_with,
    unavailable_with,
)
from heymoa.infrastructure.tools.search_args import run_queries, to_note_ids, to_queries
from heymoa.infrastructure.tools.spec import ToolSpec, to_one_line

__all__ = ["build_proposal_open", "summarize_open", "target_open", "tool_specs"]

logger = logging.getLogger(__name__)

UNKNOWN_PROPOSAL = "그 번호의 명제가 이 대화에 없습니다. proposals_search 결과의 D 번호를 넘기세요."
NOT_IN_WORKSPACE = "그 명제가 딸린 회의록은 이 워크스페이스에 없습니다."
NOTES_UNAVAILABLE = "회의록 목록을 지금 읽지 못했습니다. 같은 호출을 반복하지 않고, 목록을 확인하지 못했다고 보고합니다."
PROPOSALS_UNAVAILABLE = "명제를 지금 읽지 못했습니다. 같은 호출을 반복하지 않고, 명제가 없다는 뜻이 아니라 읽기 실패라고 보고합니다."
GONE = "그 명제를 회의에서 찾지 못했습니다. 지도가 낡았을 수 있습니다. 이미 받은 인용 위치처럼 구체적인 단서가 있을 때만 추가 확인합니다."
NO_QUERY = "찾을 말을 queries 에 하나 이상 넣어 다시 부릅니다."
UNKNOWN_NOTES = (
    "notes 에 이 턴의 목록에 없는 번호가 있습니다. 지도나 노트 목록의 N 번호를 넘기세요."
)
SEARCH_UNAVAILABLE = (
    "명제 검색을 지금 쓸 수 없습니다. 명제 부재가 아닙니다. 구체적인 미확인 회의나 발언 위치가 "
    "있고 그 자료가 질문에 필요할 때만 다른 도구로 읽습니다."
)
NOTHING_FOUND = (
    "검색한 범위에서 명제를 찾지 못했습니다. 명제 정리가 안 된 회의일 수 있어 발언 부재를 뜻하지 않습니다. "
    "구체적인 미확인 회의나 인용 위치가 질문에 필요할 때만 그 자료를 읽고, 단서가 없으면 여기까지 보고합니다."
)
STALE = "{count}개는 색인에만 있고 회의의 최신 명제에서 사라져 싣지 않았습니다."
"""색인은 실시간 lane 이 쌓고 정본은 server 피드라, 그 사이 사라진 명제가 있을 수 있습니다."""


def build_proposals_search(deps: ToolDeps, limits: RenderingLimits) -> BaseTool:
    @tool("proposals_search", response_format="content_and_artifact")
    async def proposals_search(
        queries: list[str], runtime: ToolRuntime[AgentContext], notes: list[str] | None = None
    ) -> tuple[str, ToolResult]:
        """회의 중에 정리된 명제(결정·할 일·이슈·질문 등)를 뜻으로 찾아 최신 상태로 돌려줍니다.

        언제 부르나: 사람별 할 일, 주제별 결정, 아직 열린 쟁점처럼 정리된 항목을 모을 때입니다. 명제는 턴 앞에
        실리지 않아 이 도구로 찾고 proposal_open 으로 읽습니다. 발언 원문은 transcripts_search 로 찾습니다.

        인자:
        - queries: 찾을 말 1~3개. 원 질문과 뜻이 같은 다른 표현을 같이 넣습니다.
          예: ["민수 담당 할 일", "민수 님이 맡기로"]
        - notes: 이 회의들 안에서만 찾을 때의 회의록 번호. 비우면 워크스페이스 전체입니다. 예: ["N1", "N4"]

        결과 읽기: 회의 머리 `## [N2] 제목` 아래 `- [D7] 종류 · 상태 · 내용 첫 줄` 줄입니다. 줄마다 지금
        기준인 최신 판이고 「n번 바뀜」이 붙으면 번복된 것이니 proposal_open(item="D7") 으로 이력과
        근거 발언이 답에 필요할 때만 읽습니다. 0건은 발언 부재를 뜻하지 않습니다. 구체적인 미확인
        회의나 인용 위치가 있을 때만 추가 확인하고, 단서가 없으면 검색한 범위를 보고합니다.
        """
        asked = to_queries(queries)
        if not asked:
            return failed_with(NO_QUERY)
        if deps.proposals is None:
            return unavailable_with(SEARCH_UNAVAILABLE)
        context = runtime.context
        try:
            allowed = await context.sources.workspace_notes(context.turn.workspace_id)
        except ContextUnavailableError as error:
            _log("회의록 목록", error)
            return failed_with(NOTES_UNAVAILABLE)
        chosen = to_note_ids(notes, allowed, context.references)
        if chosen is None:
            return failed_with(UNKNOWN_NOTES)
        scope = NoteScopeVo(context.turn.workspace_id, chosen or allowed.note_ids)
        proposals = deps.proposals
        per_query, partial = await run_queries(
            asked,
            lambda query: context.read(
                proposals.find_similar(scope, query, limits.search_hits)
            ),
        )
        found = fuse_lists(per_query)[: limits.search_hits]
        if not found:
            return succeeded_with("", found=0, notice=f"{partial} {NOTHING_FOUND}".strip())
        return await _render_found(context, allowed, found, limits.proposal_content_chars, partial)

    return proposals_search


async def _render_found(
    context: AgentContext,
    allowed: WorkspaceNotesDto,
    found: list[FoundProposalDto],
    chars: int,
    partial: str,
) -> tuple[str, ToolResult]:
    """찾은 명제를 회의마다 피드의 최신 판으로 싣습니다. 피드를 못 읽은 회의는 그렇다고 밝힙니다."""
    by_note: dict[str, list[str]] = {}
    for each in found:
        by_note.setdefault(each.note_id, []).append(each.proposal_id)
    feeds = await asyncio.gather(*(_read_feed(context, note_id) for note_id in by_note))
    groups: list[tuple[str, list[NoteProposalDto]]] = []
    unreadable: list[str] = []
    stale = 0
    for (note_id, ids), feed in zip(by_note.items(), feeds, strict=True):
        if feed is None:
            unreadable.append(context.references.notes.label_of(note_id))
            continue
        kept = [proposal for each in ids if (proposal := feed.find(each)) is not None]
        stale += len(ids) - len(kept)
        if kept:
            groups.append((note_id, kept))
    titles = {brief.note_id: brief.title for brief in allowed.notes}
    context.read_notes.update({note_id: titles.get(note_id, "") for note_id, _ in groups})
    text = proposals.found_proposals(groups, titles, context.references, chars)
    return succeeded_with(
        text,
        found=sum(len(each) for _, each in groups),
        notice=f"{partial} {_found_notice(unreadable, stale)}".strip(),
    )


def _found_notice(unreadable: list[str], stale: int) -> str:
    parts = [STALE.format(count=stale)] if stale else []
    if unreadable:
        parts.append(f"{', '.join(unreadable)} 회의의 명제는 지금 읽지 못해 싣지 않았습니다.")
    return " ".join(parts)


async def _read_feed(context: AgentContext, note_id: str) -> NoteProposalsDto | None:
    try:
        return await context.sources.read_proposals(note_id)
    except ContextUnavailableError as error:
        _log("명제", error)
        return None


def build_proposal_open(deps: ToolDeps, around: int) -> BaseTool:
    @tool("proposal_open", response_format="content_and_artifact")
    async def proposal_open(
        item: str, runtime: ToolRuntime[AgentContext]
    ) -> tuple[str, ToolResult]:
        """명제 하나를 읽어 판 이력(오래된 판부터)과 인용 발화 앞뒤 전사를 돌려줍니다.

        언제 부르나: 결정·할 일이 바뀌었는지(번복), 누가 언제 그렇게 말했는지, 지금 기준이 무엇인지
        확인할 때입니다. 지도 줄에 「n번 바뀜」이 붙은 명제는 답하기 전에 읽습니다.

        인자: item 은 proposals_search 결과의 번호입니다. 예: item="D3"

        결과 읽기: 판 이력의 마지막 판이 지금 기준이고 앞의 판은 이력입니다. `#번호 [분:초] 화자: 말`
        줄 중 「(인용)」이 붙은 줄이 그 판의 근거 발언입니다. 「이 구간의 전사를 지금 읽지 못했습니다」는
        근거 일부를 못 본 것이니 그렇다고 밝힙니다.
        """
        context = runtime.context
        handle = context.references.proposals.item_at(item)
        if handle is None:
            return failed_with(UNKNOWN_PROPOSAL)
        try:
            allowed = await context.sources.workspace_notes(context.turn.workspace_id)
        except ContextUnavailableError as error:
            _log("회의록 목록", error)
            return failed_with(NOTES_UNAVAILABLE)
        # 번호표는 지난 턴에서 이어 받으므로, 그 사이 다른 워크스페이스로 옮겨진 회의일 수 있습니다.
        if not allowed.allows(handle.note_id):
            return failed_with(NOT_IN_WORKSPACE)
        try:
            found = await context.sources.read_proposals(handle.note_id)
        except ContextUnavailableError as error:
            _log("명제", error)
            return failed_with(PROPOSALS_UNAVAILABLE)
        proposal = found.find(handle.proposal_id)
        if proposal is None:
            return failed_with(GONE)
        windows = await _read_windows(context, handle.note_id, proposal, around)
        title = next((each.title for each in allowed.notes if each.note_id == handle.note_id), "")
        context.read_notes[handle.note_id] = title
        head = _head(item, handle, title, proposal, context.references)
        return succeeded_with(proposals.history(head, proposal, windows))

    return proposal_open


async def _read_windows(
    context: AgentContext, note_id: str, proposal: NoteProposalDto, around: int
) -> list[proposals.Window]:
    """인용 구간을 한꺼번에 읽습니다. 못 읽은 구간은 그 구간만 빠지고 이력은 그대로 갑니다."""
    ranges = proposal.cited_ranges(around)
    read = await asyncio.gather(
        *(_read_lines(context, note_id, first, last) for first, last in ranges)
    )
    return list(zip(ranges, read, strict=True))


async def _read_lines(
    context: AgentContext, note_id: str, first: int, last: int
) -> tuple[SpokenLineDto, ...] | None:
    try:
        return await context.sources.read_lines(note_id, first=first, last=last)
    except ContextUnavailableError as error:
        _log("전사 구간", error)
        return None


def _head(
    item: str,
    handle: ProposalHandle,
    title: str,
    proposal: NoteProposalDto,
    references: ChatReferences,
) -> str:
    note = references.notes.label_of(handle.note_id)
    kind = proposals.KIND_LABELS[proposal.latest.kind]
    return f"### [{item.upper()}] {kind} — [{note}] {title}"


def _log(what: str, error: ContextUnavailableError) -> None:
    logger.debug("%s을 못 읽었습니다: code=%s %s", what, type(error).__name__, failure_where(error))


def summarize_open(args: Mapping[str, Any], references: ChatReferences) -> str:
    """지도가 실은 종류와 내용 앞부분으로 무엇을 여는지 말합니다. 시제는 안 씁니다."""
    handle = references.proposals.item_at(args.get("item"))
    label = references.proposals.label_of(handle) if handle is not None else ""
    title = references.proposal_titles.get(label)
    return f"{to_one_line(title)} 바뀐 과정 보기" if title else "요약이 바뀐 과정 보기"


def target_open(args: Mapping[str, Any], references: ChatReferences) -> ToolTarget | None:
    """명제가 딸린 회의록을 칩으로 그립니다."""
    handle = references.proposals.item_at(args.get("item"))
    return ToolTarget(kind="note", id=handle.note_id) if handle else None


def summarize_search(args: Mapping[str, Any]) -> str:
    asked = to_queries(args.get("queries"))
    return f'요약 찾기 · "{" / ".join(asked)}"' if asked else "요약 찾기"


def target_search(args: Mapping[str, Any], references: ChatReferences) -> ToolTarget | None:
    asked = to_queries(args.get("queries"))
    return ToolTarget(kind="query", title=to_one_line(asked[0])) if asked else None


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    def build(deps: ToolDeps) -> BaseTool:
        return build_proposal_open(deps, limits.proposal_window_lines)

    def build_search(deps: ToolDeps) -> BaseTool:
        return build_proposals_search(deps, limits)

    return (
        ToolSpec(
            name="proposals.search",
            bundle="proposals.search",
            kind="read",
            credential=None,
            build=build_search,
            max_chars=limits.tool_result_chars,
            summarize=summarize_search,
            target=target_search,
        ),
        ToolSpec(
            name="proposal.open",
            bundle="proposal.open",
            kind="read",
            credential=None,
            build=build,
            max_chars=limits.tool_result_chars,
            summarize=lambda _args: "요약이 바뀐 과정 보기",
            describe=summarize_open,
            target=target_open,
        ),
    )
