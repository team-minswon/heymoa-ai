"""붙인 것을 먼저, 나머지는 목록으로.

**무엇을 통째로 싣고 무엇을 검색으로 닿을지는 계약에 없습니다.** server 도 web 도 범위 목록만
넘기고 그 해석은 여기 있습니다. 그래서 이 규칙을 바꿔도 저쪽 둘은 안 바뀝니다.

지금 규칙: **요약은 통째로, 전사는 검색으로.** 요약은 이미 상한(4,000자)이 있어 노트 수에
선형이지만 전사는 상한이 없습니다. 범위에 회의록을 서넛 붙이면 그대로 provider 400 입니다.

**그래서 범위에 붙은 노트를 검색에서 빼지 않습니다.** 예전 `whole_note`는 전사까지 들고 있어서
검색이 그 노트를 다시 찾으면 근거가 두 벌이었지만, 지금은 요약만 싣습니다 — 빼면 그 회의의
전사에 닿을 길이 아예 없어집니다. 검색 경계는 도구(`transcripts.search`)가 턴 범위로 잡습니다.
"""

from heymoa.infrastructure.agent.chatbot.context.retrievers.base import Retriever
from heymoa.infrastructure.rendering import notes
from heymoa.infrastructure.runtime import AgentContext

__all__ = ["Scoped"]


class Scoped(Retriever):
    def __init__(self, summary_chars: int) -> None:
        self._summary_chars = summary_chars

    async def build_block(self, context: AgentContext) -> str:
        turn = context.turn
        found = await context.sources.workspace_notes(turn.workspace_id)
        # 프로젝트는 펼치지 않고 목록을 좁힙니다. 멤버십이 요청 사이에 바뀌고 노트가 수천 개일
        # 수 있어서, 스코프에 노트 id 를 통째로 박아 두면 그 시점 스냅숏이 굳어 버립니다.
        index = notes.index(found.within(turn.project_ids))
        if turn.project_ids:
            selected = "선택 프로젝트: " + ", ".join(turn.project_ids)
            index = selected + "\n\n" + index
        if not turn.note_ids:
            return index
        scoped = [await context.sources.note(note_id) for note_id in turn.note_ids]
        context.read_notes.update({each.note_id: each.title for each in scoped})
        return "\n\n".join([notes.scoped(scoped, self._summary_chars), index])
