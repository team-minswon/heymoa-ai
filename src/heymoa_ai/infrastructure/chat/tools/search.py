"""전사 시맨틱 검색.

**워크스페이스 경계가 여기 걸립니다.** `transcript_embeddings`에 `workspace_id` 컬럼이
없어서(APP-78 결정), 검색 전에 그 워크스페이스의 노트 목록을 받아 `note_id IN (…)`으로 좁힙니다.
목록을 캐시하지 않습니다 — 회의 중에 노트가 늘어나고, stale이면 방금 끝난 회의가 빠집니다.
"""

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa_ai.infrastructure.chat.runtime import ChatContext
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps

__all__ = ["build_transcripts_search"]

MAX_LIMIT = 10


def build_transcripts_search(deps: ChatDeps) -> BaseTool:
    @tool("transcripts.search")
    async def transcripts_search(
        query: str, runtime: ToolRuntime[ChatContext], limit: int = 5
    ) -> str:
        """회의 전사를 의미로 검색합니다.

        제목·요약에 없는 본문 얘기를 찾을 때 씁니다 (예: "결제 모듈 리팩터링 얘기 언제 나왔어?").
        어느 회의가 있었는지를 묻는 질문에는 `notes.list`가 낫습니다.
        """
        notes = await deps.context_client.workspace_notes(runtime.context.turn.workspace_id)
        note_ids = [n.noteId for n in notes]
        if not note_ids:
            return "이 워크스페이스에는 아직 노트가 없습니다."
        titles = {n.noteId: n.title for n in notes}
        vector = await deps.embeddings.aembed_query(query)
        hits = await deps.store.search(note_ids, vector, limit=min(limit, MAX_LIMIT))
        if not hits:
            return "검색된 전사가 없습니다. 아직 분석되지 않은 회의일 수 있습니다."
        return "\n\n".join(
            f"[`{h.note_id}` {titles.get(h.note_id, '')} {h.start_ms // 60000}분]\n{h.text}"
            for h in hits
        )

    return transcripts_search
