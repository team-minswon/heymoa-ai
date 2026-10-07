"""profile 이 고른 보조 블록입니다. 상황 블록 바로 뒤, 이번 질문 앞에 실립니다.

둘 다 지도가 이미 부른 노트 컨텍스트(`context.sources.note`, 턴 안에서 한 번만 당김)를 다시 읽어 HTTP 를
늘리지 않습니다. 블록을 더하려면 정책(`ContextSources`)에 한 칸, 여기 함수 하나, `_BUILDERS` 에 한 줄입니다.
"""

import asyncio
import logging
from collections.abc import Awaitable, Callable, Mapping

from heymoa.application.dto.notes import NoteSnapshotDto
from heymoa.application.policies.chat import ContextBlock, ContextSources, ResolvedProfile
from heymoa.application.policies.chat_scope import MEETING_STATUSES, REVIEWABLE_STATUS
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.infrastructure.rendering.data_tags import fence
from heymoa.infrastructure.runtime import AgentContext

__all__ = ["context_blocks"]

logger = logging.getLogger(__name__)


async def context_blocks(profile: ResolvedProfile, context: AgentContext) -> str:
    """profile 이 고른 보조 블록을 이어 붙입니다. 고른 것이 없거나 실을 것이 없으면 빈 문자열입니다."""
    if not profile.spec.context or profile.sources is None:
        return ""
    sources = profile.sources
    built = await asyncio.gather(
        *(_BUILDERS[name](sources, context) for name in profile.spec.context)
    )
    return "\n\n".join(block for block in built if block)


async def _recent_transcript(sources: ContextSources, context: AgentContext) -> str:
    """진행 중인 회의마다 마지막 확정 발언 몇 줄입니다."""
    spec = sources.recent_transcript
    sections = []
    for note_id in await _notes(context, lambda each: each.meeting_status in MEETING_STATUSES):
        snapshot = await _read(context, note_id)
        if snapshot is None or not snapshot.lines:
            continue
        label = context.references.notes.label_of(note_id)
        lines = [
            f"[{_clock(line.start_ms)}] {line.speaker or '화자 미상'}: {line.text[: spec.line_chars]}"
            for line in snapshot.lines[-spec.lines :]
        ]
        sections.append("\n".join([f"[{label}] 최근 발언", *lines]))
    return fence("recent", "\n\n".join(sections))


async def _review_digest(sources: ContextSources, context: AgentContext) -> str:
    """검토 가능한 회의마다 분석 개요 첫머리와 이름 없는 화자 수입니다."""
    spec = sources.review_digest
    sections = []
    for note_id in await _notes(
        context, lambda each: each.analysis_flow_status == REVIEWABLE_STATUS
    ):
        snapshot = await _read(context, note_id)
        if snapshot is None:
            continue
        label = context.references.notes.label_of(note_id)
        rows = [f"[{label}] 검토 현황"]
        if snapshot.summary is not None and snapshot.summary.overview:
            rows.append(f"분석 개요: {snapshot.summary.overview[: spec.overview_chars]}")
        if (unnamed := _unnamed_speakers(snapshot)) is not None:
            rows.append(f"이름 없는 화자: {unnamed}명")
        sections.append("\n".join(rows))
    return fence("review", "\n\n".join(sections))


async def _notes(context: AgentContext, keep: Callable[..., bool]) -> list[str]:
    """상태가 맞고 이 워크스페이스에 있는 범위 회의입니다.

    지도와 같은 경계(`WorkspaceNotesDto.allows`)를 지납니다. 상태 필드만 보고 읽으면 다른 워크스페이스의
    노트 id 가 섞인 요청에서 그 회의의 전사가 모델에 실립니다. 목록을 못 읽으면 아무것도 싣지 않습니다.
    """
    wanted = [each.note_id for each in context.turn.note_states if keep(each)]
    if not wanted:
        return []
    try:
        found = await context.sources.workspace_notes(context.turn.workspace_id)
    except ContextUnavailableError:
        return []
    return [note_id for note_id in wanted if found.allows(note_id)]


async def _read(context: AgentContext, note_id: str) -> NoteSnapshotDto | None:
    """못 읽으면 블록만 빠지고 턴은 갑니다. 같은 노트는 지도가 이미 읽어 대개 캐시에서 옵니다."""
    try:
        return await context.sources.note(note_id)
    except ContextUnavailableError as error:
        logger.debug(
            "보조 블록 노트 조회 실패: note_id=%s exception=%s", note_id, type(error).__name__
        )
        return None


def _unnamed_speakers(snapshot: NoteSnapshotDto) -> int | None:
    """지정되지 않은 화자 수입니다. server 가 지정 여부를 안 보내면 None 이라 줄을 싣지 않습니다.

    표시 문자열(「화자 A」 꼴)로 판정하지 않습니다. server 의 표시 규칙이 바뀌면 조용히 틀립니다.
    """
    if not snapshot.lines or any(line.speaker_assigned is None for line in snapshot.lines):
        return None
    return len({line.speaker for line in snapshot.lines if not line.speaker_assigned})


def _clock(start_ms: int) -> str:
    minutes, seconds = divmod(start_ms // 1000, 60)
    return f"{minutes:02d}:{seconds:02d}"


_BUILDERS: Mapping[ContextBlock, Callable[[ContextSources, AgentContext], Awaitable[str]]] = {
    "recent_transcript": _recent_transcript,
    "review_digest": _review_digest,
}
