"""노트 목록·읽기 도구.

**`workspace_id`가 도구 인자가 아닙니다.** 모델이 값을 정할 수 있게 되면 남의 워크스페이스를
찍습니다. `runtime.context`에서 읽고, 그 인자는 `tool_call_schema`에서 빠져 모델에게 안 보입니다.
"""

from langchain.tools import ToolRuntime, tool
from langchain_core.tools import BaseTool

from heymoa_ai.infrastructure.chat.runtime import ChatContext
from heymoa_ai.infrastructure.chat.tools.result import ToolResult, success
from heymoa_ai.infrastructure.chat.tools.spec import ToolSpec
from heymoa_ai.infrastructure.chat.tools.types import ChatDeps

__all__ = ["MAX_TRANSCRIPT_CHARS", "SPECS"]

MAX_TRANSCRIPT_CHARS = 8000
"""도구 결과는 `ToolMessage`로 **checkpoint에 영속화됩니다.**

도구 루프를 쓰는 이상 피할 수 없어서, 대신 크기를 막습니다. 안 막으면 긴 회의 하나를
읽는 것만으로 그 chat의 모든 후속 턴 프롬프트가 영원히 커집니다.
"""


def build_notes_list(deps: ChatDeps) -> BaseTool:
    @tool("notes_list", response_format="content_and_artifact")
    async def notes_list(runtime: ToolRuntime[ChatContext]) -> tuple[str, ToolResult]:
        """워크스페이스의 노트 목록을 돌려줍니다.

        제목·날짜·회의 상태·요약 유무만 있습니다. 본문이 필요하면 `notes_read`를 쓰세요.
        """
        notes = await deps.context_client.workspace_notes(runtime.context.turn.workspace_id)
        if not notes:
            return success("이 워크스페이스에는 아직 노트가 없습니다.")
        return success(
            "\n".join(
                f"- `{n.noteId}` {n.title} ({n.createdAt[:10]}, {n.meetingStatus}, "
                f"요약 {'있음' if n.hasAnalysis else '없음'})"
                for n in notes
            )
        )

    return notes_list


def build_notes_read(deps: ChatDeps) -> BaseTool:
    @tool("notes_read", response_format="content_and_artifact")
    async def notes_read(note_id: str, runtime: ToolRuntime[ChatContext]) -> tuple[str, ToolResult]:
        """노트 하나의 전사와 요약을 통째로 읽습니다.

        `note_id`는 `notes_list`나 `transcripts_search` 결과에서 고릅니다.
        """
        # **우리가 경계를 겁니다.** 계약의 `getInternalNoteContext`는 파라미터가
        # `noteId`와 내부 토큰 둘뿐이라 **server는 호출자 워크스페이스를 모릅니다** —
        # 404를 낼 수가 없습니다. 여기서 안 막으면 유저가 메시지에 남의 노트 id를 적는
        # 것만으로 그 회의 전사가 통째로 프롬프트에 실립니다.
        allowed = await deps.context_client.workspace_notes(runtime.context.turn.workspace_id)
        if note_id not in {n.noteId for n in allowed}:
            return success("그 노트는 이 워크스페이스에 없습니다.")
        note = await deps.context_client.note_context(note_id)
        transcript = "\n".join(line.text for line in note.transcript) or "(전사가 아직 없습니다)"
        if len(transcript) > MAX_TRANSCRIPT_CHARS:
            transcript = (
                transcript[:MAX_TRANSCRIPT_CHARS]
                + "\n\n(전사가 길어 앞부분만 실었습니다. 뒤쪽이 필요하면 "
                "`transcripts_search`로 찾으세요)"
            )
        summary = (
            f"요약: {note.analysis.overview}\n액션아이템: {note.analysis.actionItems}"
            if note.analysis
            else "이 회의는 아직 진행 중이라 요약이 없습니다."
        )
        return success(f"# {note.title}\n\n{summary}\n\n## 전사\n{transcript}")

    return notes_read


SPECS: tuple[ToolSpec, ...] = (
    ToolSpec(name="notes.list", kind="read", credential=None, build=build_notes_list),
    ToolSpec(name="notes.read", kind="read", credential=None, build=build_notes_read),
)
