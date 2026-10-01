"""붙인 것을 먼저, 나머지는 목록으로.

무엇을 통째로 싣고 무엇을 검색으로 닿을지는 계약에 없습니다. server 도 web 도 범위 목록만
넘기고 그 해석은 여기 있습니다. 그래서 이 규칙을 바꿔도 저쪽 둘은 안 바뀝니다.

지금 규칙: 요약은 통째로, 전사는 상한 안이면 통째로 아니면 검색으로, 승인 항목은 색인으로.
요약은 이미 상한(4,000자)이 있어 노트 수에 선형이지만 전사는 상한이 없습니다. 범위에 긴
회의록을 서넛 붙이면 그대로 provider 400 이라 `scoped_transcript_chars` 를 넘는 전사는 안 싣고
그 사실을 블록에 적습니다. 승인 항목은 질문과 무관하게 늘 필요한 근거라 모델이 목록 도구를
부를지 고를 일이 아니고, 정책 상한만큼 코드가 싣습니다. 할 일은 id 순 앞쪽에 안 들 수 있어
따로 읽어 싣습니다.

범위에 붙은 노트를 검색에서 빼지 않습니다. 긴 전사는 여기 안 실리므로 빼면 그 회의의 전사에
닿을 길이 없어집니다. 짧은 전사가 실린 회의를 검색이 다시 찾으면 근거가 두 벌이지만, 그건
프롬프트가 "전사가 실린 회의록은 다시 읽지 않는다" 로 막습니다. 검색 경계(붙인 범위 먼저, 그다음
워크스페이스)는 도구와 보정 리트리버가 같이 쓰는 `services/scoped_search.py` 에 있습니다.

절마다 `<evidence>` 태그로 감쌉니다(`rendering/data_tags.py`). 근거는 지시와 같은 system 메시지에
실려서, 감싸지 않으면 전사 속 문장이 지시와 같은 자리에 섭니다. 근거는 `docs/issues/APP-764-agent-execution/docs/prompt-v2-research.md` 3절.
"""

import asyncio
import logging
from collections.abc import Sequence
from functools import partial

from heymoa.application.dto.notes import NoteProposals, NoteSnapshot, WorkspaceNotes
from heymoa.application.dto.project_knowledge import (
    KnowledgeItems,
    KnowledgeItemsRead,
    KnowledgePage,
    KnowledgeReader,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.project_knowledge import ProjectKnowledge
from heymoa.application.policies.chat import ProposalMapSpec, RenderingLimits
from heymoa.application.services.chat_references import ChatReferences
from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.chatbot.context.retrievers.base import (
    KNOWLEDGE,
    NOTES,
    PROJECTS,
    PROPOSALS,
    SCOPE,
    Retriever,
)
from heymoa.infrastructure.llm.template import Sections
from heymoa.infrastructure.rendering import notes, project_knowledge, proposals
from heymoa.infrastructure.rendering.data_tags import fence
from heymoa.infrastructure.runtime import AgentContext

__all__ = ["Scoped"]

logger = logging.getLogger(__name__)

NO_PROJECT_SELECTED = "선택 프로젝트: 없음. 프로젝트 승인 지식은 프로젝트를 선택해야 읽습니다."


class Scoped(Retriever):
    def __init__(
        self,
        limits: RenderingLimits,
        knowledge: ProjectKnowledge | None,
        proposal_map: ProposalMapSpec,
    ) -> None:
        self._limits = limits
        self._knowledge = knowledge
        self._proposal_map = proposal_map

    async def build_sections(self, context: AgentContext) -> Sections:
        turn = context.turn
        references = context.references
        sections = dict.fromkeys((SCOPE, PROPOSALS, PROJECTS, NOTES, KNOWLEDGE), "")
        sections[SCOPE], sections[NOTES] = await self._note_sections(context)
        if self._proposal_map.enabled:
            sections[PROPOSALS] = await self._proposals(context)
        if turn.project_ids:
            labels = ", ".join(notes.project_label(each, references) for each in turn.project_ids)
            sections[PROJECTS] = "선택 프로젝트: " + labels
        else:
            sections[PROJECTS] = NO_PROJECT_SELECTED
        if turn.project_ids and self._knowledge is not None:
            sections[KNOWLEDGE] = await self._approved(self._knowledge, context)
        return {name: fence(name, body) for name, body in sections.items()}

    async def _note_sections(self, context: AgentContext) -> tuple[str, str]:
        turn = context.turn
        references = context.references
        try:
            found = await context.sources.workspace_notes(turn.workspace_id)
        except ContextUnavailableError as error:
            logger.debug(
                "회의록 목록 없이 범위를 싣습니다: code=%s %s",
                type(error).__name__,
                failure_where(error),
            )
            return self._scope((), None, references, turn.note_ids), notes.INDEX_UNAVAILABLE
        # 요청의 범위 id는 워크스페이스 밖일 수 있으므로 도구와 같은 권한선으로 거릅니다.
        inside = [note_id for note_id in turn.note_ids if found.allows(note_id)]
        scoped, unavailable = await self._scoped_notes(context, inside)
        scope = self._scope(scoped, found, references, unavailable)
        # 선택 프로젝트의 회의록을 앞에 두되 나머지도 싣습니다. 목록이 지도라 빠진 것은 없는 것으로 읽힙니다.
        return scope, notes.index(found.focused_on(turn.project_ids), references)

    async def _proposals(self, context: AgentContext) -> str:
        """범위 회의마다 명제 지도를 싣습니다. 범위 절이 이미 회의 번호를 매긴 뒤라 번호가 같습니다."""
        try:
            found = await context.sources.workspace_notes(context.turn.workspace_id)
        except ContextUnavailableError:
            return ""
        inside = [note_id for note_id in context.turn.note_ids if found.allows(note_id)]
        read = await asyncio.gather(*(_read_proposals(context, note_id) for note_id in inside))
        titles = {brief.note_id: brief.title for brief in found.notes}
        return proposals.proposal_map(
            list(zip(inside, read, strict=True)),
            titles,
            context.references,
            self._limits.proposal_map_items,
            self._limits.proposal_content_chars,
        )

    def _scope(
        self,
        snapshots: Sequence[NoteSnapshot],
        found: WorkspaceNotes | None,
        references: ChatReferences,
        unavailable: Sequence[str],
    ) -> str:
        if self._loads_whole_scope(snapshots):
            return notes.scoped(
                snapshots,
                references,
                self._limits.summary_chars,
                self._limits.scoped_transcript_chars,
                unavailable,
            )
        return notes.scoped_index(
            snapshots, found, references, self._limits.index_summary_chars, unavailable
        )

    def _loads_whole_scope(self, snapshots: Sequence[NoteSnapshot]) -> bool:
        """범위 절에 요약 전문과 상한 안의 전사를 싣나, 색인만 싣나. 여기서는 늘 싣습니다."""
        return True

    def _loads_whole_knowledge(
        self,
        items: Sequence[KnowledgeItems | KnowledgeReadFailure],
        tasks: Sequence[KnowledgeItems | KnowledgeReadFailure],
    ) -> bool:
        """승인 항목·할 일을 읽은 그대로 싣나, 앞부분만 잘라 싣나. 여기서는 늘 그대로입니다."""
        return True

    async def _scoped_notes(
        self, context: AgentContext, note_ids: list[str]
    ) -> tuple[list[NoteSnapshot], list[str]]:
        scoped: list[NoteSnapshot] = []
        unavailable: list[str] = []
        for note_id in note_ids:
            try:
                snapshot = await context.sources.note(note_id)
            except ContextUnavailableError as error:
                logger.debug(
                    "범위 회의록을 못 읽어 빼고 싣습니다: code=%s %s",
                    type(error).__name__,
                    failure_where(error),
                )
                unavailable.append(note_id)
                continue
            scoped.append(snapshot)
            context.read_notes[snapshot.note_id] = snapshot.title
        return scoped, unavailable

    async def _approved(self, knowledge: ProjectKnowledge, context: AgentContext) -> str:
        """선택 프로젝트마다 승인 항목 첫 페이지와 할 일을 싣습니다. 못 읽은 것은 없는 것과 다르게 싣습니다.

        읽기는 한꺼번에 기다리고, 싣기는 프로젝트·절 순서대로 해서 번호(K)가 턴마다 같게 붙습니다.
        """
        projects = context.turn.project_ids
        found = await self._read_approved(knowledge, context)
        references = context.references
        covers = self._limits.knowledge_index_tasks >= self._limits.knowledge_index_items
        whole = self._loads_whole_knowledge(found[::2], found[1::2])
        listed = (
            _as_read
            if whole
            else partial(project_knowledge.headlines, chars=self._limits.index_item_chars)
        )
        blocks = []
        for project, items, tasks in zip(projects, found[::2], found[1::2], strict=True):
            # 할 일 읽기가 항목 색인보다 크면, kind 로 걸렀든 옛 서버의 섞인 앞쪽이든 색인의 할 일을
            # 다 덮습니다. 그때만 색인에서 할 일을 빼 두 번 싣지 않습니다.
            tasks_read = isinstance(tasks, KnowledgeItems) and covers
            blocks.append(
                project_knowledge.index(
                    project, listed(items), references, without_tasks=tasks_read
                )
                if isinstance(items, KnowledgeItems)
                else project_knowledge.index_unavailable(project, items, references)
            )
            blocks.append(
                project_knowledge.tasks(project, listed(tasks), references)
                if isinstance(tasks, KnowledgeItems)
                else project_knowledge.tasks_unavailable(project, tasks, references)
            )
        body = "\n\n".join(blocks)
        return body if whole else f"{project_knowledge.HEADLINES_NOTE}\n\n{body}"

    async def _read_approved(
        self, knowledge: ProjectKnowledge, context: AgentContext
    ) -> list[KnowledgeItems | KnowledgeReadFailure]:
        """프로젝트마다 승인 항목과 할 일을 차례로 번갈아 둔 읽기 결과입니다."""
        return await asyncio.gather(
            *(
                self._read(knowledge, context, project, kind, limit)
                for project in context.turn.project_ids
                for kind, limit in (
                    (None, self._limits.knowledge_index_items),
                    (ProposalKind.ACTION_ITEM, self._limits.knowledge_index_tasks),
                )
            )
        )

    @staticmethod
    async def _read(
        knowledge: ProjectKnowledge,
        context: AgentContext,
        project_id: str,
        kind: ProposalKind | None,
        limit: int,
    ) -> KnowledgeItems | KnowledgeReadFailure:
        """요청을 만들 수 없는 것(사용자 id 가 비었거나 TSID 가 아닌 경우)도 실패로 싣고 턴을 죽이지
        않습니다. 회의록 목록과 전사는 그대로 실려야 합니다.
        """
        try:
            reader = KnowledgeReader.of_turn(context.turn)
            query = KnowledgeItemsRead(
                parse_tsid(project_id), None, KnowledgePage(None, limit), kind
            )
            return await knowledge.read_items(reader, query)
        except KnowledgeReadError as error:
            logger.debug(
                "승인 목록을 못 읽어 실패로 싣습니다: code=%s %s", error.code, failure_where(error)
            )
            return error.code
        except ValueError as error:
            code = KnowledgeReadFailure.INVALID_REQUEST
            logger.debug(
                "승인 목록 요청을 못 만들어 실패로 싣습니다: code=%s %s", code, failure_where(error)
            )
            return code


async def _read_proposals(context: AgentContext, note_id: str) -> NoteProposals | None:
    """못 읽은 회의는 `None` 입니다. 한 회의의 실패가 다른 회의의 지도를 막지 않습니다."""
    try:
        return await context.sources.read_proposals(note_id)
    except ContextUnavailableError as error:
        logger.debug(
            "명제를 못 읽어 읽지 못했다고 싣습니다: code=%s %s",
            type(error).__name__,
            failure_where(error),
        )
        return None


def _as_read(value: KnowledgeItems) -> KnowledgeItems:
    return value
