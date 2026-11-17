"""붙인 범위를 먼저 채우고 모자란 만큼 워크스페이스로 넓히는 전사 검색을 담습니다."""

from heymoa.application.dto.notes import WorkspaceNotesDto
from heymoa.application.interfaces.search.transcript_search import RetrievedHitDto, TranscriptReader
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.value_objects.search import NoteScopeVo

__all__ = ["search_scope_first"]


async def search_scope_first(
    search: TranscriptReader,
    allowed: WorkspaceNotesDto,
    turn: ChatTurn,
    query: str,
    want: int,
) -> list[RetrievedHitDto]:
    """붙인 범위를 먼저 채우고 모자란 만큼 워크스페이스로 넓혀 검색합니다. 범위가 없으면 한 번만 부릅니다."""
    everything = NoteScopeVo(allowed.note_ids)
    pinned = allowed.within(turn.project_ids).note_ids if turn.project_ids else ()
    inside_workspace = tuple(note_id for note_id in turn.note_ids if allowed.allows(note_id))
    scoped = tuple(dict.fromkeys((*inside_workspace, *pinned)))
    if not scoped:
        return await search.find_similar(everything, query, want)

    inside = await search.find_similar(NoteScopeVo(scoped), query, want)
    if len(inside) >= want:
        return inside

    seen = {retrieved.hit.note_id for retrieved in inside}
    outside = await search.find_similar(everything, query, want)
    return (
        inside
        + [retrieved for retrieved in outside if retrieved.hit.note_id not in seen][
            : want - len(inside)
        ]
    )
