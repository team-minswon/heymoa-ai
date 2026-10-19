"""회의 분석 읽기 도구. 연동 없이 쓰는 내부 도구라 `credential`이 없습니다."""

import logging
from collections.abc import Mapping
from typing import Any

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa.application.dto.notes import NoteSnapshotDto
from heymoa.application.dto.turn_events import ToolTarget
from heymoa.application.policies.chat import RenderingLimits
from heymoa.application.services.chat.chat_references import ChatReferences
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

NOTES_UNAVAILABLE = "회의록 목록을 지금 읽지 못했습니다. 같은 호출을 반복하지 않고, 목록을 확인하지 못했다고 보고합니다."
NOTE_UNAVAILABLE = "회의록을 지금 읽지 못했습니다. 같은 호출을 반복하지 않고, 요약이 없다는 뜻이 아니라 읽기 실패라고 보고합니다."


def build_meeting_summary(limits: RenderingLimits) -> BaseTool:
    @tool("meeting_summary", response_format="content_and_artifact")
    async def meeting_summary(
        note: str, runtime: ToolRuntime[AgentContext]
    ) -> tuple[str, ToolResult]:
        """회의 하나의 분석 결과(요약·액션아이템·결정사항)를 읽습니다.

        언제 부르나: 「이 회의 결론이 뭐예요」「누가 무엇을 맡았나요」처럼 회의 전체의 정리를 물을 때입니다.
        누가 정확히 무슨 말을 했는지는 이 도구가 아니라 transcripts_search 로 찾습니다.

        인자: note 는 지도·노트 목록·검색 결과에 적힌 회의록 번호입니다. 예: note="N3"

        결과 읽기: 전사는 싣지 않습니다. 진행 중이거나 분석 전인 회의는 「요약이 없습니다」로 오고,
        「저장 요약만 읽어」처럼 자료가 제한되면 없다고 답하고 끝냅니다. 일반 요약에 필요한 내용이
        없을 때만 workspace_note_agendas로 안건 요약을 읽고, 그 뒤에도 남은 질문의 대상에 한해
        명제·관련 발언을 찾습니다. 읽기 실패는 요약 부재가 아닙니다. 요약 끝의
        「(요약은 여기까지가 전부입니다)」는 다시 불러도 같다는 뜻입니다.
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
        # 넓힌 것은 아래 `read_notes` 가 `message_end.refs` 로 알립니다.
        try:
            summary = await context.sources.read_summary(note_id, context.turn)
        except ContextUnavailableError as error:
            logger.debug(
                "회의록을 못 읽었습니다: code=%s %s", type(error).__name__, failure_where(error)
            )
            return failed_with(NOTE_UNAVAILABLE)
        brief = next(each for each in allowed.notes if each.note_id == note_id)
        snapshot = NoteSnapshotDto(note_id, brief.title, brief.status, summary=summary)
        context.read_notes[note_id] = snapshot.title
        return succeeded_with(
            notes.note_outline(snapshot, limits.summary_chars),
            notice=notes.TRANSCRIPT_WITHHELD,
        )

    return meeting_summary


def summarize_read(args: Mapping[str, Any]) -> str:
    """★ **시제도 번호도 안 씁니다.** 시제는 완료된 줄에서 거짓말이 되고, 번호는 사람 말이
    아닙니다 — 어느 회의록인지는 바로 아래 칩(`target`)이 이미 말합니다."""
    return "회의 요약 읽기"


def target_read(args: Mapping[str, Any], references: ChatReferences) -> ToolTarget | None:
    """번호를 id 로 되돌려 칩을 그립니다. 제목은 아직 모릅니다 -- 도구가 돌기 전이라 스냅숏이 없습니다."""
    note_id = references.notes.item_at(args.get("note"))
    return ToolTarget(kind="note", id=note_id) if note_id else None


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    """예산을 얹은 선언입니다."""

    def build(deps: ToolDeps) -> BaseTool:
        return build_meeting_summary(limits)

    return (
        ToolSpec(
            name="meeting.summary",
            bundle="meeting.summary",
            kind="read",
            credential=None,
            build=build,
            max_chars=limits.tool_result_chars,
            summarize=summarize_read,
            target=target_read,
        ),
    )
