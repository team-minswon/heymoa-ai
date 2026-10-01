"""노트 읽기 도구. 연동 없이 쓰는 내부 도구라 `credential`이 없습니다."""

import logging
from collections.abc import Mapping
from typing import Any

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa.application.dto.notes import NoteSnapshot, PassageBudget
from heymoa.application.dto.turn_events import ToolTarget
from heymoa.application.interfaces.note_passages import NotePassages
from heymoa.application.policies.chat import RenderingLimits
from heymoa.application.services.chat_references import ChatReferences
from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.infrastructure.rendering import notes
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.result import ToolResult, failed_with, succeeded_with
from heymoa.infrastructure.tools.spec import ToolSpec

__all__ = ["tool_specs"]

logger = logging.getLogger(__name__)

NOT_IN_WORKSPACE = "그 노트는 이 워크스페이스에 없습니다."
"""**권한입니다.** 범위와 달리 이것은 못 넘습니다 -- server 는 호출자의 워크스페이스를 몰라서
404 를 못 내고, 그 경계를 우리가 겁니다."""

UNKNOWN_NOTE = "그 번호의 회의록이 이 턴의 목록에 없습니다. 목록이나 검색 결과의 N 번호를 넘기세요."
"""번호표에 없는 번호입니다. 서버에 묻기 전에 여기서 끝나고 모델에게 어디서 고를지 알립니다."""

NOTES_UNAVAILABLE = "회의록 목록을 지금 읽지 못했습니다. 한 번 더 부르거나, 확인하지 못했다고 밝히고 다른 자료로 답합니다."
NOTE_UNAVAILABLE = "회의록을 지금 읽지 못했습니다. 한 번 더 부르거나, 확인하지 못했다고 밝히고 다른 자료로 답합니다."


def build_notes_read(deps: ToolDeps, limits: RenderingLimits) -> BaseTool:
    @tool("notes_read", response_format="content_and_artifact")
    async def notes_read(
        note: str, runtime: ToolRuntime[AgentContext], query: str | None = None
    ) -> tuple[str, ToolResult]:
        """노트 하나의 요약과 전사를 읽습니다.

        `note` 는 노트 목록이나 전사 검색 결과에 적힌 번호(`N3`)입니다.
        전사가 길면 요약만 오고 전사는 안 옵니다. 그때 `query` 에 찾을 내용(예: "제출일")을 주면
        그 회의 전사 안에서 맞는 대목을 앞뒤 발언과 함께 시간순으로 돌려줍니다.
        일부만 실린 회의록에 답이 안 보이면 없다고 하기 전에 query 를 주어 찾습니다.
        요약은 길면 뒤가 잘리고, 잘린 데까지가 전부라 다시 읽어도 더 오지 않습니다.
        """
        context = runtime.context
        note_id = context.references.notes.item_at(note)
        if note_id is None:
            return failed_with(UNKNOWN_NOTE)
        # 경계는 우리가 겁니다. server는 호출자의 워크스페이스를 몰라서 404를 못 냅니다.
        try:
            allowed = await context.sources.workspace_notes(context.turn.workspace_id)
        except ContextUnavailableError as error:
            logger.debug(
                "회의록 목록을 못 읽었습니다: code=%s %s",
                type(error).__name__,
                failure_where(error),
            )
            return failed_with(NOTES_UNAVAILABLE)
        if not allowed.allows(note_id):
            return succeeded_with(NOT_IN_WORKSPACE)
        # ★ **범위는 힌트입니다.** 붙인 회의록은 먼저 볼 곳이지 못 넘는 담장이 아니라,
        # 모델이 범위 밖 노트를 지목해도 엽니다. 못 넘는 선은 위의 워크스페이스 하나입니다.
        #
        # **넓힌 것을 조용히 넓히지 않습니다.** 아래 `read_notes` 가 곧 알림입니다 --
        # 범위 밖 노트가 `message_end.refs` 에 서는 것으로 사용자가 압니다. 그래서
        # 새 프레임을 만들지 않습니다.
        try:
            snapshot = await context.sources.note(note_id)
        except ContextUnavailableError as error:
            logger.debug(
                "회의록을 못 읽었습니다: code=%s %s", type(error).__name__, failure_where(error)
            )
            return failed_with(NOTE_UNAVAILABLE)
        context.read_notes[note_id] = snapshot.title
        if notes.fits_note(snapshot, limits.summary_chars, limits.note_chars):
            return succeeded_with(notes.note(snapshot, limits.summary_chars))
        if not query:
            return succeeded_with(
                notes.note_outline(snapshot, limits.summary_chars),
                notice=notes.transcript_withheld(snapshot),
            )
        return await _find_in_note(deps.passages, snapshot, query, limits)

    return notes_read


async def _find_in_note(
    passages: NotePassages, snapshot: NoteSnapshot, query: str, limits: RenderingLimits
) -> tuple[str, ToolResult]:
    """긴 회의록 안에서 질의에 맞는 대목만 싣습니다. 대목 합은 도구 결과 상한 안입니다."""
    budget = PassageBudget(
        limits.passage_hits, limits.passage_context_lines, limits.tool_result_chars
    )
    found = await passages.find_passages(snapshot, query, budget)
    if not found:
        return succeeded_with(
            notes.note_outline(snapshot, limits.summary_chars), found=0, notice=notes.NO_PASSAGES
        )
    return succeeded_with(
        notes.note_passages(snapshot, found, limits.summary_chars),
        found=len(found),
        notice=notes.PASSAGES_FOUND,
    )


def summarize_read(args: Mapping[str, Any]) -> str:
    """★ **시제도 번호도 안 씁니다.** 시제는 완료된 줄에서 거짓말이 되고, 번호는 사람 말이
    아닙니다 — 어느 회의록인지는 바로 아래 칩(`target`)이 이미 말합니다."""
    return "회의록 읽기"


def target_read(args: Mapping[str, Any], references: ChatReferences) -> ToolTarget | None:
    """번호를 id 로 되돌려 칩을 그립니다. 제목은 아직 모릅니다 -- 도구가 돌기 전이라 스냅숏이 없습니다."""
    note_id = references.notes.item_at(args.get("note"))
    return ToolTarget(kind="note", id=note_id) if note_id else None


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    """예산을 얹은 선언입니다. 노트는 전사 전문이 와서 다른 도구보다 넉넉합니다."""

    def build(deps: ToolDeps) -> BaseTool:
        return build_notes_read(deps, limits)

    return (
        ToolSpec(
            name="notes.read",
            bundle="notes.read",
            kind="read",
            credential=None,
            build=build,
            max_chars=limits.note_chars,
            summarize=summarize_read,
            target=target_read,
        ),
    )
