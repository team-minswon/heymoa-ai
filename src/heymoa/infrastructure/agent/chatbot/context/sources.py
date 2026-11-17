"""profile 이 고른 보조 블록입니다. 상황 블록 바로 뒤, 이번 질문 앞에 실립니다.

요약은 지도와 같은 턴의 결과를 쓰고, 화자 현황과 최근 발언은 필요한 범위만 별도로 읽습니다.
블록을 더하려면 정책(`ContextSources`)에 한 칸, 여기 함수 하나, `_BUILDERS` 에 한 줄입니다.
"""

from collections.abc import Awaitable, Callable, Mapping

from heymoa.application.policies.chat import ContextBlock, ContextSources, ResolvedProfile
from heymoa.application.policies.chat_scope import MEETING_STATUSES, REVIEWABLE_STATUS
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.infrastructure.rendering.data_tags import fence
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["context_blocks"]


async def context_blocks(
    profile: ResolvedProfile, context: AgentContext, phrases: Mapping[str, str]
) -> str:
    """profile 이 고른 보조 블록을 이어 붙입니다. 고른 것이 없거나 실을 것이 없으면 빈 문자열입니다."""
    if not profile.spec.context or profile.sources is None:
        return ""
    sources = profile.sources
    built = [await _BUILDERS[name](sources, context, phrases) for name in profile.spec.context]
    return "\n\n".join(block for block in built if block)


async def _recent_transcript(
    sources: ContextSources, context: AgentContext, phrases: Mapping[str, str]
) -> str:
    """진행 중인 회의마다 마지막 순번 구간의 확정 발언입니다."""
    spec = sources.recent_transcript
    sections = []
    for note_id in await _notes(context, lambda each: each.meeting_status in MEETING_STATUSES):
        try:
            recent = await context.sources.read_recent_lines(note_id, context.turn, spec.lines)
        except ContextUnavailableError:
            continue
        if not recent:
            continue
        label = context.references.notes.label_of(note_id)
        unknown = phrases["chat/sources/speaker_unknown"]
        lines = [
            f"[{_clock(line.start_ms)}] {line.speaker or unknown}: {line.text[: spec.line_chars]}"
            for line in recent
        ]
        sections.append("\n".join([f"[{label}] {phrases['chat/sources/recent']}", *lines]))
    return fence("recent", "\n\n".join(sections))


async def _review_digest(
    sources: ContextSources, context: AgentContext, phrases: Mapping[str, str]
) -> str:
    """검토 가능한 회의마다 분석 개요 첫머리와 이름 없는 화자 수입니다."""
    spec = sources.review_digest
    sections = []
    for note_id in await _notes(
        context, lambda each: each.analysis_flow_status == REVIEWABLE_STATUS
    ):
        label = context.references.notes.label_of(note_id)
        rows = [f"[{label}] {phrases['chat/sources/review']}"]
        try:
            summary = await context.sources.read_summary(note_id, context.turn)
            if summary is not None and summary.overview:
                overview = summary.overview[: spec.overview_chars]
                rows.append(phrases["chat/sources/overview"].format(overview=overview))
        except ContextUnavailableError:
            rows.append(phrases["chat/sources/overview_unavailable"])
        try:
            unnamed = await context.sources.read_unnamed_speaker_count(note_id, context.turn)
            rows.append(phrases["chat/sources/unnamed"].format(count=unnamed))
        except ContextUnavailableError:
            rows.append(phrases["chat/sources/speakers_unavailable"])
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


def _clock(start_ms: int) -> str:
    minutes, seconds = divmod(start_ms // 1000, 60)
    return f"{minutes:02d}:{seconds:02d}"


_BUILDERS: Mapping[
    ContextBlock, Callable[[ContextSources, AgentContext, Mapping[str, str]], Awaitable[str]]
] = {
    "recent_transcript": _recent_transcript,
    "review_digest": _review_digest,
}
