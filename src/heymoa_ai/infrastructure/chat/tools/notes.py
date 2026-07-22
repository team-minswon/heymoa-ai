"""노트 목록·읽기 도구.

**`workspace_id`가 도구 인자가 아닙니다.** 모델이 값을 정할 수 있게 되면 남의 워크스페이스를
찍습니다. `runtime.context`에서 읽고, 그 인자는 `tool_call_schema`에서 빠져 모델에게 안 보입니다.
"""

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa_ai.infrastructure.chat.runtime import ChatContext
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps

__all__ = ["build_notes_list", "build_notes_read"]


def build_notes_list(deps: ChatDeps) -> BaseTool:
    @tool("notes.list")
    async def notes_list(runtime: ToolRuntime[ChatContext]) -> str:
        """워크스페이스의 노트 목록을 돌려줍니다.

        제목·날짜·회의 상태·요약 유무만 있습니다. 본문이 필요하면 `notes.read`를 쓰세요.
        """
        notes = await deps.context_client.workspace_notes(runtime.context.turn.workspace_id)
        if not notes:
            return "이 워크스페이스에는 아직 노트가 없습니다."
        return "\n".join(
            f"- `{n.noteId}` {n.title} ({n.createdAt[:10]}, {n.meetingStatus}, "
            f"요약 {'있음' if n.hasAnalysis else '없음'})"
            for n in notes
        )

    return notes_list


def build_notes_read(deps: ChatDeps) -> BaseTool:
    @tool("notes.read")
    async def notes_read(note_id: str) -> str:
        """노트 하나의 전사와 요약을 통째로 읽습니다.

        `note_id`는 `notes.list`나 `transcripts.search` 결과에서 고릅니다.
        """
        # ponytail: 워크스페이스 경계를 server의 404에 기댑니다. 우리가 막으려면
        # 목록을 한 번 더 받아야 하는데 왕복이 두 배가 됩니다
        note = await deps.context_client.note_context(note_id)
        transcript = "\n".join(line.text for line in note.transcript) or "(전사가 아직 없습니다)"
        summary = (
            f"요약: {note.analysis.overview}\n액션아이템: {note.analysis.actionItems}"
            if note.analysis
            else "이 회의는 아직 진행 중이라 요약이 없습니다."
        )
        return f"# {note.title}\n\n{summary}\n\n## 전사\n{transcript}"

    return notes_read
