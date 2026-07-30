"""노트 읽기 도구. 연동 없이 쓰는 내부 도구라 `credential`이 없습니다."""

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa.infrastructure.rendering import notes
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolDeps
from heymoa.infrastructure.tools.result import ToolResult, success
from heymoa.infrastructure.tools.spec import ToolSpec

__all__ = ["SPECS"]

MAX_NOTE_CHARS = 8000
"""전사 전문이 오는 도구라 다른 도구보다 넉넉합니다."""

NOT_IN_WORKSPACE = "그 노트는 이 워크스페이스에 없습니다."


def build_notes_read(deps: ToolDeps) -> BaseTool:
    @tool("notes_read", response_format="content_and_artifact")
    async def notes_read(
        note_id: str, runtime: ToolRuntime[AgentContext]
    ) -> tuple[str, ToolResult]:
        """노트 하나의 요약과 전사를 통째로 읽습니다.

        `note_id`는 노트 목록이나 전사 검색 결과에서 고릅니다.
        전사가 길면 앞부분만 옵니다. 뒤쪽이 필요하면 전사 검색을 쓰세요.
        """
        # 경계는 우리가 겁니다. server는 호출자의 워크스페이스를 몰라서 404를 못 냅니다.
        context = runtime.context
        allowed = await context.sources.workspace_notes(context.turn.workspace_id)
        if not allowed.allows(note_id):
            return success(NOT_IN_WORKSPACE)
        return success(notes.note(await context.sources.note(note_id)))

    return notes_read


SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="notes.read",
        bundle="notes.read",
        kind="read",
        credential=None,
        build=build_notes_read,
        max_chars=MAX_NOTE_CHARS,
    ),
)
