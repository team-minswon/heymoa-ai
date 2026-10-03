"""붙인 범위를 먼저 채우고 모자란 만큼 워크스페이스로 넓히는 전사 검색입니다.

검색 도구와 보정 리트리버가 같은 경로를 씁니다. 한쪽에만 두면 모델이 부른 검색과 코드가
미리 돌린 검색이 다른 범위를 봅니다.
"""

from heymoa.application.dto.notes import WorkspaceNotesDto
from heymoa.application.interfaces.transcript_search import RetrievedHitDto, TranscriptReader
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
    """붙인 범위를 **먼저** 채우고 모자란 만큼 워크스페이스로 넓힙니다.

    한 번에 다 던지면 거리순 상한이 전역이라, 범위 밖 회의록이 더 가깝다는 이유로
    **붙인 회의록을 결과에서 통째로 밀어냅니다.** 사용자가 A 를 지목했는데 A 를 아예
    안 본 답이 나오는 자리입니다.

    범위가 없으면 왕복이 하나입니다 -- 좁힐 것이 없어 두 번 부를 이유가 없습니다.
    """
    everything = NoteScopeVo(turn.workspace_id, allowed.note_ids)
    pinned = allowed.within(turn.project_ids).note_ids if turn.project_ids else ()
    # ★ **`turn.note_ids` 는 요청 본문 값입니다.** 범위 밖은 힌트라 넘어가도 되지만
    # **워크스페이스 밖은 권한**이라 안 됩니다. 여기서 안 거르면 아무도 안 거릅니다 --
    # `NoteScopeVo.workspace_id` 는 질의에 안 쓰이고(`transcript_units` 에 workspace
    # 컬럼이 없습니다) SQL 은 `note_id in (...)` 하나로만 좁힙니다.
    inside_workspace = tuple(note_id for note_id in turn.note_ids if allowed.allows(note_id))
    scoped = tuple(dict.fromkeys((*inside_workspace, *pinned)))
    if not scoped:
        return await search.find_similar(everything, query, want)

    inside = await search.find_similar(NoteScopeVo(turn.workspace_id, scoped), query, want)
    if len(inside) >= want:
        return inside

    # 넓힐 때도 경계는 워크스페이스입니다. 방금 본 것은 빼고 남은 자리만 채웁니다.
    seen = {retrieved.hit.note_id for retrieved in inside}
    outside = await search.find_similar(everything, query, want)
    return (
        inside
        + [retrieved for retrieved in outside if retrieved.hit.note_id not in seen][
            : want - len(inside)
        ]
    )
