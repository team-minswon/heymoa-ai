"""전사 시맨틱 검색 도구."""

from collections.abc import Mapping
from typing import Any

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa.application.dto.notes import WorkspaceNotes
from heymoa.application.dto.turn_events import ToolTarget
from heymoa.application.interfaces.transcript_search import RetrievedHit
from heymoa.application.policies.chat import RenderingLimits
from heymoa.domain.entities.chat import ChatTurn
from heymoa.domain.value_objects.search import NoteScope
from heymoa.infrastructure.observability.retrieval import record_channels
from heymoa.infrastructure.rendering import transcripts
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.result import ToolResult, succeeded_with
from heymoa.infrastructure.tools.spec import ToolSpec, to_one_line

__all__ = ["tool_specs"]

DEFAULT_HITS = 5
"""모델이 `limit`을 안 넘겼을 때의 조각 수입니다. 정책의 `search_hits`가 위를 막습니다."""


def build_transcripts_search(deps: ToolDeps, max_hits: int) -> BaseTool:
    @tool("transcripts_search", response_format="content_and_artifact")
    async def transcripts_search(
        query: str, runtime: ToolRuntime[AgentContext], limit: int = DEFAULT_HITS
    ) -> tuple[str, ToolResult]:
        """회의 전사를 의미로 검색합니다.

        제목이나 요약에 없는 본문 얘기를 찾을 때 씁니다.
        예: "결제 모듈 리팩터링 얘기 언제 나왔어?"
        결과의 `note_id`로 그 노트를 통째로 읽을 수 있습니다.
        """
        context = runtime.context
        turn = context.turn
        # 이 목록이 곧 검색 경계입니다. 여기 없는 노트는 결과에 못 나옵니다.
        allowed = await context.sources.workspace_notes(turn.workspace_id)
        # ★ **경계는 워크스페이스 하나입니다.** 붙인 범위는 **먼저 볼 곳**이지 후보에서
        # 나머지를 빼는 담장이 아닙니다 -- 범위가 붙는 순간 검색 집합이 그 안으로 닫히면
        # "옆 회의록에 답이 있는데 없다고 답하는" 턴이 됩니다.
        #
        # **넓힌 것을 조용히 넓히지 않습니다.** 아래 `read_notes` 가 곧 알림입니다 --
        # 범위 밖 노트가 `message_end.refs` 에 서는 것으로 사용자가 압니다.
        want = min(limit, max_hits)
        found = await _scope_first(deps, allowed, turn, query, want)
        # 어느 인출 레인이 올렸는지 개수만 남깁니다. 질의도 결과 본문도 안 싣습니다.
        record_channels(found)
        # 조각에는 제목이 없습니다. 이미 손에 있는 목록에서 붙입니다 -- 조회를 더 돌지 않습니다.
        by_id = {brief.note_id: brief.title for brief in allowed.notes}
        context.read_notes.update(
            {found_hit.hit.note_id: by_id.get(found_hit.hit.note_id, "") for found_hit in found}
        )
        return succeeded_with(transcripts.hits(found), found=len(found))

    return transcripts_search


async def _scope_first(
    deps: ToolDeps,
    allowed: WorkspaceNotes,
    turn: ChatTurn,
    query: str,
    want: int,
) -> list[RetrievedHit]:
    """붙인 범위를 **먼저** 채우고 모자란 만큼 워크스페이스로 넓힙니다.

    한 번에 다 던지면 거리순 상한이 전역이라, 범위 밖 회의록이 더 가깝다는 이유로
    **붙인 회의록을 결과에서 통째로 밀어냅니다.** 사용자가 A 를 지목했는데 A 를 아예
    안 본 답이 나오는 자리입니다.

    범위가 없으면 왕복이 하나입니다 -- 좁힐 것이 없어 두 번 부를 이유가 없습니다.
    """
    everything = NoteScope(turn.workspace_id, allowed.note_ids)
    pinned = allowed.within(turn.project_ids).note_ids if turn.project_ids else ()
    # ★ **`turn.note_ids` 는 요청 본문 값입니다.** 범위 밖은 힌트라 넘어가도 되지만
    # **워크스페이스 밖은 권한**이라 안 됩니다. 여기서 안 거르면 아무도 안 거릅니다 --
    # `NoteScope.workspace_id` 는 질의에 안 쓰이고(`transcript_units` 에 workspace
    # 컬럼이 없습니다) SQL 은 `note_id in (...)` 하나로만 좁힙니다.
    #
    # `pinned` 는 `allowed.within(...)` 을 지나 이미 안전하고, 넓히는 2차 패스도
    # `everything` 이라 안전합니다. **1차만 뚫려 있었습니다.**
    inside_workspace = tuple(note_id for note_id in turn.note_ids if allowed.allows(note_id))
    scoped = tuple(dict.fromkeys((*inside_workspace, *pinned)))
    if not scoped:
        return await deps.search.find_similar(everything, query, want)

    inside = await deps.search.find_similar(NoteScope(turn.workspace_id, scoped), query, want)
    if len(inside) >= want:
        return inside

    # 넓힐 때도 경계는 워크스페이스입니다. 방금 본 것은 빼고 남은 자리만 채웁니다.
    seen = {retrieved.hit.note_id for retrieved in inside}
    outside = await deps.search.find_similar(everything, query, want)
    return (
        inside
        + [retrieved for retrieved in outside if retrieved.hit.note_id not in seen][
            : want - len(inside)
        ]
    )


def summarize_search(args: Mapping[str, Any]) -> str:
    """★ **시제를 안 씁니다.** 이 한 줄은 도는 동안과 끝난 뒤 **양쪽에서** 그대로 서 있습니다
    (`tool_call_result` 는 조회 결과 본문을 안 싣습니다). 「…하는 중」이면 체크 표시가 붙은
    완료된 줄에 「검색 중」이 남습니다. 도는지 끝났는지는 web 의 빛과 점이 말합니다."""
    query = to_one_line(args.get("query"))
    return f'전사 검색 · "{query}"' if query else "전사 검색"


def target_search(args: Mapping[str, Any]) -> ToolTarget | None:
    query = to_one_line(args.get("query"))
    return ToolTarget(kind="query", title=query) if query else None


def tool_specs(limits: RenderingLimits) -> tuple[ToolSpec, ...]:
    def build(deps: ToolDeps) -> BaseTool:
        return build_transcripts_search(deps, limits.search_hits)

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
