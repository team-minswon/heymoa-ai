"""턴마다 싣는 지도입니다. 본문 없이 무엇이 어디 있는지만 번호로 싣습니다."""

import logging
from collections.abc import Mapping, Sequence
from functools import partial

from heymoa.application.dto.notes import NoteSnapshotDto, WorkspaceNotesDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeItemsDto,
    KnowledgeItemsReadDto,
    KnowledgePageDto,
    KnowledgeReaderDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.knowledge.project_knowledge import ProjectKnowledge
from heymoa.application.policies.chat import RenderingLimits
from heymoa.application.services.chat.chat_references import ChatReferences
from heymoa.application.services.failure_sites import failure_where
from heymoa.domain.exceptions import ContextUnavailableError
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.agent.chatbot.context.retrievers.base import (
    KNOWLEDGE,
    NOTES,
    PROJECTS,
    SCOPE,
    Retriever,
)
from heymoa.infrastructure.llm.prompts.template import Sections
from heymoa.infrastructure.rendering import notes, project_knowledge
from heymoa.infrastructure.rendering.data_tags import fence
from heymoa.infrastructure.turn_context import AgentContext

__all__ = ["TurnMap"]

logger = logging.getLogger(__name__)


class TurnMap(Retriever):
    def __init__(
        self,
        limits: RenderingLimits,
        knowledge: ProjectKnowledge | None,
        phrases: Mapping[str, str],
    ) -> None:
        self._limits = limits
        self._knowledge = knowledge
        self._phrases = phrases

    async def build_sections(self, context: AgentContext) -> Sections:
        turn = context.turn
        references = context.references
        sections = dict.fromkeys((SCOPE, PROJECTS, NOTES, KNOWLEDGE), "")
        sections[SCOPE], sections[NOTES] = await self._note_sections(context)
        if turn.project_ids:
            labels = ", ".join(notes.project_label(each, references) for each in turn.project_ids)
            sections[PROJECTS] = self._phrases["chat/map/projects"].format(labels=labels)
        else:
            sections[PROJECTS] = self._phrases["chat/map/no_project"]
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
            return self._scope((), None, references, turn.note_ids), notes.index_unavailable(
                self._phrases
            )
        inside = [note_id for note_id in turn.note_ids if found.allows(note_id)]
        scoped, unavailable = await self._scoped_notes(context, inside, found)
        scope = self._scope(scoped, found, references, unavailable)
        return scope, notes.index(found.focused_on(turn.project_ids), references, self._phrases)

    def _scope(
        self,
        snapshots: Sequence[NoteSnapshotDto],
        found: WorkspaceNotesDto | None,
        references: ChatReferences,
        unavailable: Sequence[str],
    ) -> str:
        return notes.scoped_index(
            snapshots,
            found,
            references,
            self._limits.index_summary_chars,
            self._phrases,
            unavailable,
        )

    async def _scoped_notes(
        self, context: AgentContext, note_ids: list[str], found: WorkspaceNotesDto
    ) -> tuple[list[NoteSnapshotDto], list[str]]:
        scoped: list[NoteSnapshotDto] = []
        unavailable: list[str] = []
        briefs = {each.note_id: each for each in found.notes}
        for note_id in note_ids:
            try:
                summary = await context.sources.read_summary(note_id, context.turn)
            except ContextUnavailableError as error:
                logger.debug(
                    "범위 회의록을 못 읽어 빼고 싣습니다: code=%s %s",
                    type(error).__name__,
                    failure_where(error),
                )
                unavailable.append(note_id)
                continue
            brief = briefs[note_id]
            snapshot = NoteSnapshotDto(note_id, brief.title, brief.status, summary=summary)
            scoped.append(snapshot)
            context.read_notes[snapshot.note_id] = snapshot.title
        return scoped, unavailable

    async def _approved(self, knowledge: ProjectKnowledge, context: AgentContext) -> str:
        """선택 프로젝트마다 승인 항목 첫 페이지와 할 일을 싣습니다. 못 읽은 것은 없는 것과 다르게 싣습니다."""
        projects = context.turn.project_ids
        found = await self._read_approved(knowledge, context)
        references = context.references
        covers = self._limits.knowledge_index_tasks >= self._limits.knowledge_index_items
        listed = partial(project_knowledge.headlines, chars=self._limits.index_item_chars)
        phrases = self._phrases
        blocks = []
        for project, items, tasks in zip(projects, found[::2], found[1::2], strict=True):
            tasks_read = isinstance(tasks, KnowledgeItemsDto) and covers
            blocks.append(
                project_knowledge.index(
                    project, listed(items), references, phrases, without_tasks=tasks_read
                )
                if isinstance(items, KnowledgeItemsDto)
                else project_knowledge.index_unavailable(project, items, references, phrases)
            )
            blocks.append(
                project_knowledge.tasks(project, listed(tasks), references, phrases)
                if isinstance(tasks, KnowledgeItemsDto)
                else project_knowledge.tasks_unavailable(project, tasks, references, phrases)
            )
        return f"{phrases[project_knowledge.HEADLINES_NOTE]}\n\n" + "\n\n".join(blocks)

    async def _read_approved(
        self, knowledge: ProjectKnowledge, context: AgentContext
    ) -> list[KnowledgeItemsDto | KnowledgeReadFailure]:
        """프로젝트마다 승인 항목과 할 일을 번갈아 읽은 결과를 돌려줍니다."""
        return [
            await self._read(knowledge, context, project, kind, limit)
            for project in context.turn.project_ids
            for kind, limit in (
                (None, self._limits.knowledge_index_items),
                (ProposalKind.ACTION_ITEM, self._limits.knowledge_index_tasks),
            )
        ]

    @staticmethod
    async def _read(
        knowledge: ProjectKnowledge,
        context: AgentContext,
        project_id: str,
        kind: ProposalKind | None,
        limit: int,
    ) -> KnowledgeItemsDto | KnowledgeReadFailure:
        """근거 하나를 읽습니다. 요청을 만들 수 없는 것도 실패로 싣고 턴을 이어 갑니다."""
        try:
            reader = KnowledgeReaderDto.of_turn(context.turn)
            query = KnowledgeItemsReadDto(
                parse_tsid(project_id), None, KnowledgePageDto(None, limit), kind
            )
            return await context.read(knowledge.read_items(reader, query))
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
