"""명제 열기 도구. 지도에서 고른 명제 하나의 판 이력과 인용 발화 앞뒤 전사를 엽니다.

연동 없이 쓰는 내부 도구라 `credential` 이 없습니다.
"""

import asyncio
import logging
from collections.abc import Mapping
from typing import Any

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa.application.dto.notes import NoteProposal, SpokenLine
from heymoa.application.dto.turn_events import ToolTarget
from heymoa.application.policies.chat import RenderingLimits
from heymoa.application.services.chat_references import ChatReferences, ProposalHandle
from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.infrastructure.rendering import proposals
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.result import ToolResult, failed_with, succeeded_with
from heymoa.infrastructure.tools.spec import ToolSpec, to_one_line

__all__ = ["build_proposal_open", "summarize_open", "target_open", "tool_specs"]

logger = logging.getLogger(__name__)

UNKNOWN_PROPOSAL = "그 번호의 명제가 이 대화의 명제 지도에 없습니다. 명제 지도의 D 번호를 넘기세요."
NOT_IN_WORKSPACE = "그 명제가 딸린 회의록은 이 워크스페이스에 없습니다."
NOTES_UNAVAILABLE = "회의록 목록을 지금 읽지 못했습니다. 한 번 더 부르거나, 확인하지 못했다고 밝히고 다른 자료로 답합니다."
PROPOSALS_UNAVAILABLE = "명제를 지금 읽지 못했습니다. 한 번 더 부르거나, 확인하지 못했다고 밝히고 전사 검색으로 찾습니다."
GONE = "그 명제를 회의에서 찾지 못했습니다. 지도가 낡았을 수 있으니 전사 검색으로 찾습니다."


def build_proposal_open(deps: ToolDeps, around: int) -> BaseTool:
    @tool("proposal_open", response_format="content_and_artifact")
    async def proposal_open(
        item: str, runtime: ToolRuntime[AgentContext]
    ) -> tuple[str, ToolResult]:
        """명제 지도의 명제 하나를 엽니다. 판 이력(오래된 판부터)과 인용 발화 앞뒤 전사를 돌려줍니다.

        `item` 은 명제 지도의 번호(`D3`)입니다. 결정·할 일이 바뀌었는지, 누가 언제 그렇게
        말했는지 확인할 때 씁니다. 마지막 판이 지금 기준입니다.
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
    context: AgentContext, note_id: str, proposal: NoteProposal, around: int
) -> list[proposals.Window]:
    """인용 구간을 한꺼번에 엽니다. 못 읽은 구간은 그 구간만 빠지고 이력은 그대로 갑니다."""
    ranges = proposal.cited_ranges(around)
    read = await asyncio.gather(
        *(_read_lines(context, note_id, first, last) for first, last in ranges)
    )
    return list(zip(ranges, read, strict=True))


async def _read_lines(
    context: AgentContext, note_id: str, first: int, last: int
) -> tuple[SpokenLine, ...] | None:
    try:
        return await context.sources.read_lines(note_id, first=first, last=last)
    except ContextUnavailableError as error:
        _log("전사 구간", error)
        return None


def _head(
    item: str,
    handle: ProposalHandle,
    title: str,
    proposal: NoteProposal,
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
    return f"{to_one_line(title)} 이력 보기" if title else "명제 이력 보기"


def target_open(args: Mapping[str, Any], references: ChatReferences) -> ToolTarget | None:
    """명제가 딸린 회의록을 칩으로 그립니다."""
    handle = references.proposals.item_at(args.get("item"))
    return ToolTarget(kind="note", id=handle.note_id) if handle else None


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    def build(deps: ToolDeps) -> BaseTool:
        return build_proposal_open(deps, limits.proposal_window_lines)

    return (
        ToolSpec(
            name="proposal.open",
            bundle="proposal.open",
            kind="read",
            credential=None,
            build=build,
            max_chars=limits.tool_result_chars,
            summarize=lambda _args: "명제 이력 보기",
            describe=summarize_open,
            target=target_open,
        ),
    )
