"""무엇을 읽어 근거로 삼나. 텍스트 모양은 `rendering`이 정하고 그쪽에서 봅니다.

여기서 보는 것은 **어느 창구에 무엇을 묻는가**입니다.
"""

from dataclasses import replace
from typing import Any, cast

from heymoa.application.dto.project_analysis.input import ApprovedItem, ApprovedReference
from heymoa.application.dto.project_knowledge import (
    KnowledgeEntries,
    KnowledgeItems,
    KnowledgeItemsRead,
    KnowledgeReader,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.chat import ContextKind
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.chatbot.context.retrievers import build_retriever
from heymoa.infrastructure.runtime import AgentContext
from tests.doubles.ports import Sources
from tests.factories.chat import NOTE_ID, WORKSPACE_ID, context, turn
from tests.factories.notes import PROJECT_ID, brief, snapshot, workspace
from tests.factories.policies import RENDERING


def _context(sources: Sources, **turn_kwargs: object) -> AgentContext:
    """조회 창구만 갈아끼운 실행 맥락입니다."""
    return replace(context(), sources=sources, turn=turn(**turn_kwargs))  # type: ignore[arg-type]


async def test_범위가_없으면_워크스페이스_목록만_묻는다() -> None:
    """붙은 것이 없으면 옛 `note_index` 역할과 같은 모양입니다."""
    sources = Sources(notes=workspace())

    await build_retriever(ContextKind.SCOPED, RENDERING, None).build_block(_context(sources))

    assert sources.asked == [WORKSPACE_ID]


async def test_범위가_있으면_목록과_그_노트를_같이_묻는다() -> None:
    sources = Sources(note=snapshot(NOTE_ID), notes=workspace(brief(NOTE_ID)))

    block = await build_retriever(ContextKind.SCOPED, RENDERING, None).build_block(
        _context(sources, note_ids=(NOTE_ID,))
    )

    assert sources.asked == [WORKSPACE_ID, NOTE_ID]
    assert "이 질문의 범위" in block
    # 목록도 같이 실립니다 -- 못 찾았을 때 어디를 더 볼지 모델이 알아야 합니다.
    assert "워크스페이스 노트 목록" in block


async def test_범위_노트를_근거로_기록한다() -> None:
    """`message_end.refs`가 여기서 나옵니다. 새 추적기를 만들지 않습니다."""
    sources = Sources(note=snapshot(NOTE_ID), notes=workspace(brief(NOTE_ID)))
    ctx = _context(sources, note_ids=(NOTE_ID,))

    await build_retriever(ContextKind.SCOPED, RENDERING, None).build_block(ctx)

    assert NOTE_ID in ctx.read_notes


async def test_프로젝트_범위는_목록을_좁힌다() -> None:
    """**펼치지 않습니다.** 노트가 수천 개일 수 있고 멤버십이 요청 사이에 바뀝니다."""
    mine = brief("0NOTE00000001", project_id=PROJECT_ID)
    other = brief("0NOTE00000002", project_id="01JPROJECT002", project_title="다른 것")
    sources = Sources(notes=workspace(mine, other))

    block = await build_retriever(ContextKind.SCOPED, RENDERING, None).build_block(
        _context(sources, project_ids=(PROJECT_ID,))
    )

    assert "0NOTE00000001" in block
    assert "0NOTE00000002" not in block


def test_근거_방식마다_리트리버가_하나씩_있다() -> None:
    """**profile이 `context:` 한 줄로 고릅니다.** 짝이 없으면 그 역할의 첫 요청에서 `KeyError`입니다."""
    assert all(build_retriever(kind, RENDERING, None) is not None for kind in ContextKind)


async def test_회의록이_없는_선택_프로젝트도_지식_조회_ID를_제공합니다() -> None:
    sources = Sources(notes=workspace())
    block = await build_retriever(ContextKind.SCOPED, RENDERING, None).build_block(
        _context(sources, project_ids=(PROJECT_ID,))
    )
    assert "선택 프로젝트: " + PROJECT_ID in block


class _Knowledge:
    """승인 항목 목록만 답하는 조회 창구입니다. 무엇을 물었는지와 실패 여부만 가릅니다."""

    def __init__(self, items: KnowledgeItems | None) -> None:
        self._items = items
        self.asked: list[KnowledgeItemsRead] = []

    async def read_items(
        self, reader: KnowledgeReader, query: KnowledgeItemsRead
    ) -> KnowledgeItems:
        self.asked.append(query)
        if self._items is None:
            raise KnowledgeReadError(KnowledgeReadFailure.UNAVAILABLE)
        return self._items


def _approved(number: int) -> ApprovedItem:
    return ApprovedItem(
        ApprovedReference(Tsid(number), 2),
        ProposalKind.DECISION,
        "확정된 결정",
        True,
        None,
        None,
        None,
        (),
    )


def _knowledge_context(sources: Sources, **turn_kwargs: object) -> AgentContext:
    ctx = _context(sources, **turn_kwargs)
    return replace(
        ctx, turn=replace(ctx.turn, workspace_id="0HZX2K7M9Q4AD", requested_by="0HZX2K7M9Q4AC")
    )


async def test_선택_프로젝트의_승인_항목을_id_와_revision_으로_미리_싣는다() -> None:
    knowledge = _Knowledge(KnowledgeItems(4, KnowledgeEntries((_approved(7),), False, None)))
    retriever = cast(Any, build_retriever(ContextKind.SCOPED, RENDERING, cast(Any, knowledge)))

    block = await retriever.build_block(
        _knowledge_context(Sources(notes=workspace()), project_ids=("0HZX2K7M9Q4AE",))
    )

    assert (f"`{Tsid(7)}` (revision 2)" in block, "approval_version 4" in block) == (True, True)


async def test_승인_항목_읽기_실패는_빈_목록이_아니라_실패로_싣는다() -> None:
    retriever = cast(
        Any, build_retriever(ContextKind.SCOPED, RENDERING, cast(Any, _Knowledge(None)))
    )

    block = await retriever.build_block(
        _knowledge_context(Sources(notes=workspace()), project_ids=("0HZX2K7M9Q4AE",))
    )

    assert "읽지 못했습니다: UNAVAILABLE" in block and "워크스페이스 노트 목록" in block


async def test_선택_프로젝트가_없으면_승인_항목을_묻지_않는다() -> None:
    knowledge = _Knowledge(KnowledgeItems(4, KnowledgeEntries((), False, None)))

    await cast(
        Any, build_retriever(ContextKind.SCOPED, RENDERING, cast(Any, knowledge))
    ).build_block(_knowledge_context(Sources(notes=workspace())))

    assert knowledge.asked == []


async def test_승인_항목_페이지_크기는_정책_값이다() -> None:
    knowledge = _Knowledge(KnowledgeItems(4, KnowledgeEntries((), False, None)))

    await cast(
        Any, build_retriever(ContextKind.SCOPED, RENDERING, cast(Any, knowledge))
    ).build_block(_knowledge_context(Sources(notes=workspace()), project_ids=("0HZX2K7M9Q4AE",)))

    assert knowledge.asked[0].page.limit == RENDERING.knowledge_index_items
