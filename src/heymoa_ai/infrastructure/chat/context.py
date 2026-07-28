"""컨텍스트 전략 — 무엇을 읽어 프롬프트에 넣나.

**매 턴 다시 읽습니다.** 그래서 진행 중인 회의의 최신 전사 스냅숏이 공짜로 반영되고,
그래서 전사가 graph state에 남지 않습니다. 둘은 같은 결정의 앞뒤입니다.

조립 순서는 `CachedPrompt`의 규칙을 따릅니다 — prefix(전사·목록)가 앞, 지시가 뒤입니다.
"""

from typing import Protocol

from heymoa_ai.domain.entities.chat import ChatTurn
from heymoa_ai.infrastructure.heymoa_server.schemas import NoteContext, WorkspaceNote

__all__ = ["ContextReader", "ContextStrategy", "NoteIndex", "WholeNote"]

NO_SUMMARY = "이 회의는 아직 진행 중이라 요약이 없습니다. 아래 전사는 지금까지 확정된 부분입니다."


class ContextReader(Protocol):
    """전략이 실제로 부르는 두 가지입니다.

    구체 클라이언트를 받으면 그 HTTP 구현에 묶여서 Protocol을 만든 이유가 사라집니다.
    """

    async def note_context(self, note_id: str) -> NoteContext: ...

    async def workspace_notes(self, workspace_id: str) -> list[WorkspaceNote]: ...


class ContextStrategy(Protocol):
    """상태가 없습니다 — 읽는 쪽을 인자로 받습니다.

    필드로 들고 있으면 `PROFILES`를 import 시점에 만들 수 없어서, 배선이 모듈 수준에서
    한 번 더 갈라집니다.
    """

    async def assemble(self, client: ContextReader, turn: ChatTurn) -> str: ...


class WholeNote:
    """노트 하나의 전사와 요약을 통째로 넣습니다."""

    async def assemble(self, client: ContextReader, turn: ChatTurn) -> str:
        if not turn.note_id:
            return "노트가 지정되지 않았습니다."
        note = await client.note_context(turn.note_id)
        transcript = "\n".join(line.text for line in note.transcript) or "(전사가 아직 없습니다)"
        summary = (
            f"## 요약\n{note.analysis.overview}\n\n"
            f"## 액션아이템\n{note.analysis.actionItems}\n\n"
            f"## 인사이트\n{note.analysis.insights}"
            if note.analysis
            else NO_SUMMARY
        )
        return f"# 노트: {note.title}\n\n{summary}\n\n## 전사\n{transcript}"


class NoteIndex:
    """워크스페이스의 노트 목록만 넣습니다. 본문은 도구가 필요할 때 읽습니다(APP-108)."""

    async def assemble(self, client: ContextReader, turn: ChatTurn) -> str:
        notes = await client.workspace_notes(turn.workspace_id)
        if not notes:
            return "# 워크스페이스 노트 목록\n\n(아직 노트가 없습니다)"
        lines = "\n".join(
            f"- `{n.noteId}` {n.title} ({n.createdAt[:10]}, {n.meetingStatus}, "
            f"요약 {'있음' if n.hasAnalysis else '없음'})"
            for n in notes
        )
        return f"# 워크스페이스 노트 목록\n\n{lines}"
