"""전사 시맨틱 검색 도구."""

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa.domain.value_objects.search import NoteScope, SearchHit
from heymoa.infrastructure.agent.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.result import ToolResult, success
from heymoa.infrastructure.tools.spec import ToolSpec

__all__ = ["SPECS"]

MAX_HITS = 10
NOTHING_FOUND = "찾은 것이 없습니다. 다른 말로 다시 찾아보거나 노트를 직접 읽어 보세요."


def _timestamp(start_ms: int) -> str:
    minutes, seconds = divmod(start_ms // 1000, 60)
    return f"{minutes:02d}:{seconds:02d}"


def render_hits(hits: list[SearchHit]) -> str:
    return "\n".join(f"- `{hit.note_id}` [{_timestamp(hit.start_ms)}] {hit.text}" for hit in hits)


def build_transcripts_search(deps: ToolDeps) -> BaseTool:
    @tool("transcripts_search", response_format="content_and_artifact")
    async def transcripts_search(
        query: str, runtime: ToolRuntime[AgentContext], limit: int = 5
    ) -> tuple[str, ToolResult]:
        """회의 전사를 의미로 검색합니다.

        제목이나 요약에 없는 본문 얘기를 찾을 때 씁니다.
        예: "결제 모듈 리팩터링 얘기 언제 나왔어?"
        결과의 `note_id`로 그 노트를 통째로 읽을 수 있습니다.
        """
        context = runtime.context
        # 이 목록이 곧 검색 경계입니다. 여기 없는 노트는 결과에 못 나옵니다.
        allowed = await context.sources.workspace_notes(context.turn.workspace_id)
        note_ids = tuple(
            note_id for note_id in allowed.note_ids if note_id != context.exclude_note_id
        )
        scope = NoteScope(context.turn.workspace_id, note_ids)
        hits = await deps.search.find_similar(scope, query, min(limit, MAX_HITS))
        return success(render_hits(hits) if hits else NOTHING_FOUND)

    return transcripts_search


SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="transcripts.search",
        bundle="transcripts.search",
        kind="read",
        credential=None,
        build=build_transcripts_search,
    ),
)
