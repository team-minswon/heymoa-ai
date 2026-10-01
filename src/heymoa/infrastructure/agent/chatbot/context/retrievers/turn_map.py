"""턴마다 싣는 지도입니다. 본문은 싣지 않고, 무엇이 어디 있는지만 번호로 싣습니다.

지도에 오는 것: 범위 회의록(번호·제목·날짜·상태·요약 첫머리), 명제 지도, 선택 프로젝트, 워크스페이스
노트 목록, 승인 항목·할 일 색인. **전사는 회의가 짧아도 싣지 않습니다.** 통째로 실은 근거는 모델이 그것을
전부로 믿고 「없습니다」라고 답하는 자리였고, 발언은 검색 도구가 찾아 오는 것이 맞는 길입니다.

무엇을 지도에 싣고 무엇을 도구로 꺼낼지는 계약에 없습니다. server 도 web 도 범위 목록만 넘기고 그 해석은
여기 있습니다. 읽는 순서가 번호(N·D·P·K)를 매기므로 순서를 바꾸면 지난 턴의 번호와 어긋납니다.

절마다 `<evidence>` 태그로 감쌉니다(`rendering/data_tags.py`). 근거는 지시와 같은 system 메시지에 실려서,
감싸지 않으면 자료 속 문장이 지시와 같은 자리에 섭니다. 근거는 `docs/issues/APP-764-agent-execution/docs/prompt-v2-research.md` 3절.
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

__all__ = ["TurnMap"]

logger = logging.getLogger(__name__)

NO_PROJECT_SELECTED = "선택 프로젝트: 없음. 프로젝트 승인 지식은 프로젝트를 선택해야 읽습니다."


class TurnMap(Retriever):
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
        return notes.scoped_index(
            snapshots, found, references, self._limits.index_summary_chars, unavailable
        )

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
        listed = partial(project_knowledge.headlines, chars=self._limits.index_item_chars)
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
        return f"{project_knowledge.HEADLINES_NOTE}\n\n" + "\n\n".join(blocks)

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
