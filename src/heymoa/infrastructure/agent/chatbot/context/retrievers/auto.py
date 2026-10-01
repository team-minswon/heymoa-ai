"""범위가 작으면 `scoped` 처럼 통째로, 크면 `index` 처럼 색인으로 싣습니다. 턴마다 크기를 보고 고릅니다.

**절 단위로 고릅니다.** 범위 절과 승인 지식 절이 따로 고르고, 한 절 안에서 회의록마다 섞지 않습니다.
색인이라는 안내는 절 머리에 한 번 붙는 `index` 의 문장 그대로라 프롬프트를 고치지 않아도 되고,
회의마다 섞으면 그 안내를 회의록마다 따로 달 새 문장이 필요합니다. 회의마다 고르는 것은
`scoped` 가 긴 전사 하나를 빼는 방식으로 이미 하고 있어, 그것과 다른 모드가 되려면 합으로 봐야 합니다.

문턱은 `scoped` 의 상한을 그대로 씁니다. 전사 합이 `scoped_transcript_chars`, 요약 합이 `summary_chars`,
승인 항목 합이 `knowledge_index_items`, 할 일 합이 `knowledge_index_tasks` 안이고 다음 페이지가 없을 때만
통째로 싣습니다. 그래서 통째로 실은 턴은 자르거나 뺀 것이 없고, 실린 근거가 회의 하나 몫을 넘지 않습니다.
"""

from collections.abc import Sequence

from heymoa.application.dto.notes import NoteSnapshot
from heymoa.application.dto.project_knowledge import KnowledgeItems, KnowledgeReadFailure
from heymoa.infrastructure.agent.chatbot.context.retrievers.scoped import Scoped
from heymoa.infrastructure.rendering import notes

__all__ = ["Auto"]


class Auto(Scoped):
    def _loads_whole_scope(self, snapshots: Sequence[NoteSnapshot]) -> bool:
        return notes.fits_whole(
            snapshots, self._limits.summary_chars, self._limits.scoped_transcript_chars
        )

    def _loads_whole_knowledge(
        self,
        items: Sequence[KnowledgeItems | KnowledgeReadFailure],
        tasks: Sequence[KnowledgeItems | KnowledgeReadFailure],
    ) -> bool:
        return _fits_page(items, self._limits.knowledge_index_items) and _fits_page(
            tasks, self._limits.knowledge_index_tasks
        )


def _fits_page(reads: Sequence[KnowledgeItems | KnowledgeReadFailure], limit: int) -> bool:
    """읽은 것이 전부이고 합이 상한 안인가. 못 읽은 프로젝트는 실을 것이 없어 세지 않습니다."""
    pages = [each.page for each in reads if isinstance(each, KnowledgeItems)]
    return not any(page.more for page in pages) and sum(len(page.items) for page in pages) <= limit
