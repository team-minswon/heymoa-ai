"""붙인 것을 먼저, 나머지는 목록으로.

**무엇을 통째로 싣고 무엇을 검색으로 닿을지는 계약에 없습니다.** server 도 web 도 범위 목록만
넘기고 그 해석은 여기 있습니다. 그래서 이 규칙을 바꿔도 저쪽 둘은 안 바뀝니다.

지금 규칙: **요약은 통째로, 전사는 상한 안이면 통째로 아니면 검색으로, 승인 항목은 색인으로.**
요약은 이미 상한(4,000자)이 있어 노트 수에 선형이지만 전사는 상한이 없습니다. 범위에 긴
회의록을 서넛 붙이면 그대로 provider 400 이라 `scoped_transcript_chars` 를 넘는 전사는 안 싣고
그 사실을 블록에 적습니다. 승인 항목은 질문과 무관하게 늘 필요한 근거라 모델이 목록 도구를
부를지 고를 일이 아니고, 정책 상한만큼 코드가 싣습니다.

**범위에 붙은 노트를 검색에서 빼지 않습니다.** 긴 전사는 여기 안 실리므로 빼면 그 회의의 전사에
닿을 길이 없어집니다. 짧은 전사가 실린 회의를 검색이 다시 찾으면 근거가 두 벌이지만, 그건
프롬프트가 "전사가 실린 회의록은 다시 읽지 않는다" 로 막습니다. 검색 경계(붙인 범위 먼저, 그다음
워크스페이스)는 도구와 보정 리트리버가 같이 쓰는 `services/scoped_search.py` 에 있습니다.
"""

from heymoa.application.dto.project_knowledge import (
    KnowledgeItemsRead,
    KnowledgePage,
    KnowledgeReader,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.project_knowledge import ProjectKnowledge
from heymoa.application.policies.chat import RenderingLimits
from heymoa.infrastructure.agent.chatbot.context.retrievers.base import (
    KNOWLEDGE,
    NOTES,
    PROJECTS,
    SCOPE,
    Retriever,
)
from heymoa.infrastructure.llm.template import Sections
from heymoa.infrastructure.rendering import notes, project_knowledge
from heymoa.infrastructure.runtime import AgentContext

__all__ = ["Scoped"]


class Scoped(Retriever):
    def __init__(self, limits: RenderingLimits, knowledge: ProjectKnowledge | None) -> None:
        self._limits = limits
        self._knowledge = knowledge

    async def build_sections(self, context: AgentContext) -> Sections:
        turn = context.turn
        found = await context.sources.workspace_notes(turn.workspace_id)
        references = context.references
        sections: dict[str, str] = {SCOPE: "", PROJECTS: "", NOTES: "", KNOWLEDGE: ""}
        # 범위 id 는 요청 본문 값이라 워크스페이스 밖일 수 있습니다. 도구와 같은 선으로 거릅니다.
        inside = [note_id for note_id in turn.note_ids if found.allows(note_id)]
        if inside:
            scoped = [await context.sources.note(note_id) for note_id in inside]
            context.read_notes.update({each.note_id: each.title for each in scoped})
            sections[SCOPE] = notes.scoped(
                scoped,
                references,
                self._limits.summary_chars,
                self._limits.scoped_transcript_chars,
            )
        if turn.project_ids:
            labels = ", ".join(notes.project_label(each, references) for each in turn.project_ids)
            sections[PROJECTS] = "선택 프로젝트: " + labels
        # 프로젝트는 펼치지 않고 목록을 좁힙니다. 멤버십이 요청 사이에 바뀌고 노트가 수천 개일
        # 수 있어서, 스코프에 노트 id 를 통째로 박아 두면 그 시점 스냅숏이 굳어 버립니다.
        sections[NOTES] = notes.index(found.within(turn.project_ids), references)
        if turn.project_ids and self._knowledge is not None:
            sections[KNOWLEDGE] = "\n\n".join(
                [
                    await self._approved_items(self._knowledge, context, project)
                    for project in turn.project_ids
                ]
            )
        return sections

    async def _approved_items(
        self, knowledge: ProjectKnowledge, context: AgentContext, project_id: str
    ) -> str:
        """선택 프로젝트의 승인 항목 첫 페이지입니다. 못 읽은 것은 없는 것과 다르게 싣습니다.

        요청을 만들 수 없는 것(`requestedBy` 가 표시 이름이라 TSID 가 아닌 경우)도 실패로 싣고
        턴을 죽이지 않습니다. 회의록 목록과 전사는 그대로 실려야 합니다.
        """
        turn = context.turn
        try:
            reader = KnowledgeReader(parse_tsid(turn.workspace_id), parse_tsid(turn.requested_by))
            query = KnowledgeItemsRead(
                parse_tsid(project_id),
                None,
                KnowledgePage(None, self._limits.knowledge_index_items),
            )
            items = await knowledge.read_items(reader, query)
            return project_knowledge.index(project_id, items, context.references)
        except KnowledgeReadError as error:
            return project_knowledge.index_unavailable(project_id, error.code, context.references)
        except ValueError:
            return project_knowledge.index_unavailable(
                project_id, KnowledgeReadFailure.INVALID_REQUEST, context.references
            )
