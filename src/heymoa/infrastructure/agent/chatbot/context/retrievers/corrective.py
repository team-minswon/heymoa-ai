"""가져온 근거가 질문에 모자라면 코드가 먼저 넓힙니다.

`Scoped` 가 실은 블록(범위 요약·짧은 전사·노트 목록·승인 항목 색인)에 질문의 낱말이 얼마나
겹치는지를 재고, 정책 문턱 아래면 검색 도구와 같은 경로 로 전사를 미리 찾아 뒤에 붙입니다.
모델이 "검색을 부를지" 를 정하던 자리를 코드가 가져가고, 도구는 그대로 남아 코드가 못 잡은
것은 모델이 여전히 넓힐 수 있습니다.
"""

import logging

from heymoa.application.policies.chat import TurnLimits
from heymoa.application.services.context_sufficiency import coverage
from heymoa.application.services.failure_sites import failure_where
from heymoa.application.services.scoped_search import search_scope_first
from heymoa.domain.exceptions import DomainError
from heymoa.infrastructure.agent.chatbot.context.retrievers.base import SEARCHED
from heymoa.infrastructure.agent.chatbot.context.retrievers.scoped import Scoped
from heymoa.infrastructure.llm.template import Sections
from heymoa.infrastructure.rendering import transcripts
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolDeps

__all__ = ["SEARCH_FAILED", "SEARCHED_HEADING", "Corrective"]

logger = logging.getLogger(__name__)

SEARCHED_HEADING = "# 질문과 맞닿은 전사 (미리 검색했습니다)"
SEARCH_FAILED = (
    "# 질문과 맞닿은 전사\n(전사 검색을 못 했습니다. 전사 검색 도구로 다시 시도할 수 있습니다)"
)


class Corrective(Scoped):
    def __init__(self, limits: TurnLimits, deps: ToolDeps) -> None:
        super().__init__(limits.rendering, deps.knowledge)
        self._correction = limits.correction
        self._search = deps.search

    async def build_sections(self, context: AgentContext) -> Sections:
        sections = dict(await super().build_sections(context))
        evidence = "\n\n".join(sections.values())
        if coverage(context.turn.message, evidence) >= self._correction.min_overlap:
            return sections
        return {**sections, SEARCHED: await self._searched(context)}

    async def _searched(self, context: AgentContext) -> str:
        """도구가 쓰는 검색 경로 그대로입니다. 못 찾은 것과 못 읽은 것을 가릅니다."""
        turn = context.turn
        try:
            allowed = await context.sources.workspace_notes(turn.workspace_id)
            found = await search_scope_first(
                self._search, allowed, turn, turn.message, self._correction.search_hits
            )
        except DomainError as error:
            logger.debug(
                "보정 검색을 못 해 실패로 싣습니다: code=%s %s",
                type(error).__name__,
                failure_where(error),
            )
            return SEARCH_FAILED
        by_id = {brief.note_id: brief.title for brief in allowed.notes}
        context.read_notes.update(
            {each.hit.note_id: by_id.get(each.hit.note_id, "") for each in found}
        )
        return f"{SEARCHED_HEADING}\n{transcripts.hits(found, context.references)}"
