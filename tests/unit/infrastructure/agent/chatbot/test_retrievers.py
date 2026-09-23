"""무엇을 읽어 근거로 삼나. 텍스트 모양은 `rendering`이 정하고 그쪽에서 봅니다.

여기서 보는 것은 **어느 창구에 무엇을 묻는가**입니다.
"""

from dataclasses import replace
from typing import Any, cast
from unittest.mock import Mock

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
from heymoa.application.interfaces.transcript_search import RetrievedHit, TranscriptSearch
from heymoa.application.policies.chat import ContextKind
from heymoa.application.policies.retrieval import RetrievalChannel
from heymoa.application.services.chat_references import KnowledgeHandle
from heymoa.domain.exceptions import ContextUnavailableError, SearchUnavailableError
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.search import NoteScope, SearchHit
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.agent.chatbot.context.retrievers import build_retriever
from heymoa.infrastructure.agent.chatbot.context.retrievers.corrective import (
    SEARCH_FAILED,
    SEARCHED_HEADING,
)
from heymoa.infrastructure.rendering import notes
from heymoa.infrastructure.runtime import AgentContext
from heymoa.infrastructure.tools.catalog import ToolDeps
from tests.doubles.ports import Sources
from tests.factories.chat import NOTE_ID, WORKSPACE_ID, context, turn
from tests.factories.notes import PROJECT_ID, TITLE, brief, snapshot, workspace
from tests.factories.policies import RENDERING, TURN, transport


def _deps(knowledge: Any = None, search: Any = None) -> ToolDeps:
    return ToolDeps(
        search=search if search is not None else Mock(spec=TranscriptSearch),
        external=transport(),
        knowledge=knowledge,
    )


async def _block(retriever: Any, ctx: AgentContext) -> str:
    """섹션을 하나로 이어 봅니다. 자리는 프롬프트가 정하고 여기서는 무엇이 실렸는지만 봅니다."""
    return "\n\n".join(value for value in (await retriever.build_sections(ctx)).values() if value)


def _context(sources: Sources, **turn_kwargs: object) -> AgentContext:
    """조회 창구만 갈아끼운 실행 맥락입니다."""
    return replace(context(), sources=sources, turn=turn(**turn_kwargs))  # type: ignore[arg-type]


async def test_범위가_없으면_워크스페이스_목록만_묻는다() -> None:
    """붙은 것이 없으면 옛 `note_index` 역할과 같은 모양입니다."""
    sources = Sources(notes=workspace())

    await build_retriever(ContextKind.SCOPED, TURN, _deps()).build_sections(_context(sources))

    assert sources.asked == [WORKSPACE_ID]


async def test_범위가_있으면_목록과_그_노트를_같이_묻는다() -> None:
    sources = Sources(note=snapshot(NOTE_ID), notes=workspace(brief(NOTE_ID)))

    block = await _block(
        build_retriever(ContextKind.SCOPED, TURN, _deps()), _context(sources, note_ids=(NOTE_ID,))
    )

    assert sources.asked == [WORKSPACE_ID, NOTE_ID]
    assert "이 질문의 범위" in block
    # 목록도 같이 실립니다 -- 못 찾았을 때 어디를 더 볼지 모델이 알아야 합니다.
    assert "워크스페이스 노트 목록" in block


async def test_범위_노트를_근거로_기록한다() -> None:
    """`message_end.refs`가 여기서 나옵니다. 새 추적기를 만들지 않습니다."""
    sources = Sources(note=snapshot(NOTE_ID), notes=workspace(brief(NOTE_ID)))
    ctx = _context(sources, note_ids=(NOTE_ID,))

    await build_retriever(ContextKind.SCOPED, TURN, _deps()).build_sections(ctx)

    assert NOTE_ID in ctx.read_notes


async def test_워크스페이스_목록_실패는_본문을_묻지_않고_자료_실패로_싣습니다() -> None:
    sources = Sources(breaks=True)

    block = await _block(
        build_retriever(ContextKind.SCOPED, TURN, _deps()),
        _context(sources, note_ids=(NOTE_ID,)),
    )

    assert sources.asked == [WORKSPACE_ID]
    assert notes.INDEX_UNAVAILABLE in block and notes.NOTE_UNAVAILABLE in block


async def test_선택_회의록_하나의_실패는_목록과_다른_자료를_지우지_않습니다() -> None:
    sources = Sources(notes=workspace(brief(NOTE_ID)))
    ctx = _context(sources, note_ids=(NOTE_ID,))

    block = await _block(build_retriever(ContextKind.SCOPED, TURN, _deps()), ctx)

    assert sources.asked == [WORKSPACE_ID, NOTE_ID]
    assert notes.NOTE_UNAVAILABLE in block and "워크스페이스 노트 목록" in block
    assert NOTE_ID not in ctx.read_notes


async def test_선택_회의록_하나가_실패해도_다른_선택_회의록은_근거로_남습니다() -> None:
    failed = "0NOTE00000002"
    available = "0NOTE00000003"

    class SelectiveSources(Sources):
        async def note(self, note_id: str):  # type: ignore[no-untyped-def]
            self.asked.append(note_id)
            if note_id == failed:
                raise ContextUnavailableError("한 회의록만 읽지 못했습니다")
            return replace(snapshot(note_id), title="읽힌 회의")

    sources = SelectiveSources(notes=workspace(brief(failed), brief(available)))
    ctx = _context(sources, note_ids=(failed, available))

    block = await _block(build_retriever(ContextKind.SCOPED, TURN, _deps()), ctx)

    assert (
        notes.NOTE_UNAVAILABLE in block,
        "읽힌 회의" in block,
        ctx.read_notes,
    ) == (True, True, {available: "읽힌 회의"})


async def test_프로젝트_범위는_목록을_좁힌다() -> None:
    """**펼치지 않습니다.** 노트가 수천 개일 수 있고 멤버십이 요청 사이에 바뀝니다."""
    mine = brief("0NOTE00000001", project_id=PROJECT_ID)
    other = brief("0NOTE00000002", project_id="01JPROJECT002", project_title="다른 것")
    sources = Sources(notes=workspace(mine, other))

    block = await _block(
        build_retriever(ContextKind.SCOPED, TURN, _deps()),
        _context(sources, project_ids=(PROJECT_ID,)),
    )

    assert TITLE in block and "다른 것" not in block


def test_근거_방식마다_리트리버가_하나씩_있다() -> None:
    """**profile이 `context:` 한 줄로 고릅니다.** 짝이 없으면 그 역할의 첫 요청에서 `KeyError`입니다."""
    assert all(build_retriever(kind, TURN, _deps()) is not None for kind in ContextKind)


async def test_회의록이_없는_선택_프로젝트도_지식_조회_ID를_제공합니다() -> None:
    sources = Sources(notes=workspace())
    block = await _block(
        build_retriever(ContextKind.SCOPED, TURN, _deps()),
        _context(sources, project_ids=(PROJECT_ID,)),
    )
    assert "선택 프로젝트: [P1]" in block


class _Knowledge:
    """승인 항목 목록만 답하는 조회 창구입니다. 무엇을 물었는지와 실패 여부만 가릅니다."""

    def __init__(self, items: KnowledgeItems | None, *, fails_tasks: bool = False) -> None:
        self._items = items
        self._fails_tasks = fails_tasks
        self.asked: list[KnowledgeItemsRead] = []

    async def read_items(
        self, reader: KnowledgeReader, query: KnowledgeItemsRead
    ) -> KnowledgeItems:
        self.asked.append(query)
        if self._items is None or (self._fails_tasks and query.kind is not None):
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
        ctx,
        turn=replace(ctx.turn, workspace_id="0HZX2K7M9Q4AD", requested_by_user_id="0HZX2K7M9Q4AC"),
    )


async def test_선택_프로젝트의_승인_항목을_번호로_미리_싣고_표가_id_와_revision_을_든다() -> None:
    knowledge = _Knowledge(KnowledgeItems(4, KnowledgeEntries((_approved(7),), False, None)))
    retriever = cast(Any, build_retriever(ContextKind.SCOPED, TURN, _deps(cast(Any, knowledge))))

    ctx = _knowledge_context(Sources(notes=workspace()), project_ids=("0HZX2K7M9Q4AE",))

    block = await _block(retriever, ctx)

    assert ("[K1] [DECISION] 확정된 결정" in block, ctx.references.items.item_at("K1")) == (
        True,
        KnowledgeHandle("0HZX2K7M9Q4AE", 4, ApprovedReference(Tsid(7), 2)),
    )


async def test_승인_항목_읽기_실패는_빈_목록이_아니라_실패로_싣는다() -> None:
    retriever = cast(
        Any, build_retriever(ContextKind.SCOPED, TURN, _deps(cast(Any, _Knowledge(None))))
    )

    block = await _block(
        retriever, _knowledge_context(Sources(notes=workspace()), project_ids=("0HZX2K7M9Q4AE",))
    )

    assert "읽지 못했습니다: UNAVAILABLE" in block and "워크스페이스 노트 목록" in block


async def test_선택_프로젝트가_없으면_승인_항목을_묻지_않는다() -> None:
    knowledge = _Knowledge(KnowledgeItems(4, KnowledgeEntries((), False, None)))

    await cast(
        Any, build_retriever(ContextKind.SCOPED, TURN, _deps(cast(Any, knowledge)))
    ).build_sections(_knowledge_context(Sources(notes=workspace())))

    assert knowledge.asked == []


async def test_승인_항목_페이지_크기는_정책_값이다() -> None:
    knowledge = _Knowledge(KnowledgeItems(4, KnowledgeEntries((), False, None)))

    await cast(
        Any, build_retriever(ContextKind.SCOPED, TURN, _deps(cast(Any, knowledge)))
    ).build_sections(_knowledge_context(Sources(notes=workspace()), project_ids=("0HZX2K7M9Q4AE",)))

    assert knowledge.asked[0].page.limit == RENDERING.knowledge_index_items


def _task(number: int, status: TaskStatus) -> ApprovedItem:
    return ApprovedItem(
        ApprovedReference(Tsid(number), 1),
        ProposalKind.ACTION_ITEM,
        f"할 일 {number}",
        True,
        status,
        None,
        None,
        (),
    )


async def test_할_일은_승인_항목과_따로_kind_와_정책_크기로_묻는다() -> None:
    knowledge = _Knowledge(KnowledgeItems(4, KnowledgeEntries((), False, None)))

    await cast(
        Any, build_retriever(ContextKind.SCOPED, TURN, _deps(cast(Any, knowledge)))
    ).build_sections(_knowledge_context(Sources(notes=workspace()), project_ids=("0HZX2K7M9Q4AE",)))

    assert sorted((str(each.kind), each.page.limit) for each in knowledge.asked) == sorted(
        [
            ("None", RENDERING.knowledge_index_items),
            ("ACTION_ITEM", RENDERING.knowledge_index_tasks),
        ]
    )


async def test_섞인_목록을_받아도_할_일_절에는_할_일만_진행_중부터_싣는다() -> None:
    """kind 를 모르는 옛 서버는 섞인 목록을 줍니다. 할 일 절은 따로 실려야 합니다."""
    mixed = (_approved(1), _task(2, TaskStatus.COMPLETED), _task(3, TaskStatus.OPEN))
    knowledge = _Knowledge(KnowledgeItems(4, KnowledgeEntries(mixed, False, None)))
    retriever = cast(Any, build_retriever(ContextKind.SCOPED, TURN, _deps(cast(Any, knowledge))))

    block = await _block(
        retriever, _knowledge_context(Sources(notes=workspace()), project_ids=("0HZX2K7M9Q4AE",))
    )
    section = block.split("의 할 일\n", 1)[1].split("\n\n", 1)[0]

    assert section.splitlines() == [
        "- [K2] [ACTION_ITEM] 할 일 3 (진행 중)",
        "- [K3] [ACTION_ITEM] 할 일 2 (완료)",
    ]


async def test_할_일을_읽었으면_승인_항목_절에는_싣지_않고_못_읽었으면_남긴다() -> None:
    """할 일 읽기는 kind 로 걸러도 옛 서버의 섞인 50개여도 항목 색인 30개의 할 일을 다 덮습니다."""
    mixed = (_approved(1), _task(2, TaskStatus.OPEN))
    read = _Knowledge(KnowledgeItems(4, KnowledgeEntries(mixed, False, None)))
    failed = _Knowledge(KnowledgeItems(4, KnowledgeEntries(mixed, False, None)), fails_tasks=True)
    ctx = _knowledge_context(Sources(notes=workspace()), project_ids=("0HZX2K7M9Q4AE",))

    blocks = [
        await _block(
            cast(Any, build_retriever(ContextKind.SCOPED, TURN, _deps(cast(Any, each)))),
            replace(ctx, references=type(ctx.references)()),
        )
        for each in (read, failed)
    ]

    assert [each.count("할 일 2 (진행 중)") for each in blocks] == [1, 1]


class _Search(TranscriptSearch):
    """검색 대역입니다. 무엇을 물었는지와 실패 여부만 가릅니다."""

    def __init__(self, hits: tuple[RetrievedHit, ...] = (), *, breaks: bool = False) -> None:
        self._hits = hits
        self.breaks = breaks
        self.queries: list[str] = []

    async def find_similar(self, scope: NoteScope, query: str, limit: int) -> list[RetrievedHit]:
        self.queries.append(query)
        if self.breaks:
            raise SearchUnavailableError("검색이 답하지 않습니다")
        return list(self._hits[:limit])


def _hit(text: str) -> RetrievedHit:
    return RetrievedHit(SearchHit(NOTE_ID, text, 30_000), frozenset({RetrievalChannel.VECTOR}))


async def test_보정_리트리버는_근거가_질문에_닿으면_검색을_안_돌린다() -> None:
    """범위 노트의 전사에 질문의 낱말이 있으면 부족이 아닙니다."""
    search = _Search((_hit("배포 얘기"),))
    retriever = build_retriever(ContextKind.CORRECTIVE, TURN, _deps(search=search))

    await retriever.build_sections(
        _context(
            Sources(note=snapshot(NOTE_ID), notes=workspace(brief(NOTE_ID))),
            note_ids=(NOTE_ID,),
            message="배포 스크립트 고치는 논의 정리",
        )
    )

    assert search.queries == []


async def test_보정_리트리버는_근거가_모자라면_질문으로_검색해_뒤에_붙인다() -> None:
    """모델이 검색을 부를지 정하던 자리를 코드가 가져갑니다. 검색 경로는 도구와 같습니다."""
    search = _Search((_hit("결제 모듈 리팩터링은 트랜잭션 경계를 다시 그린다"),))
    retriever = build_retriever(ContextKind.CORRECTIVE, TURN, _deps(search=search))
    ctx = _context(
        Sources(notes=workspace(brief(NOTE_ID))),
        message="결제 모듈 리팩터링 얘기가 어디서 나왔나요",
    )

    block = await _block(retriever, ctx)

    assert (
        search.queries,
        SEARCHED_HEADING in block,
        "트랜잭션 경계" in block,
        NOTE_ID in ctx.read_notes,
    ) == (["결제 모듈 리팩터링 얘기가 어디서 나왔나요"], True, True, True)


async def test_보정_리트리버는_검색_실패를_빈_결과로_숨기지_않는다() -> None:
    search = _Search(breaks=True)
    retriever = build_retriever(ContextKind.CORRECTIVE, TURN, _deps(search=search))

    block = await _block(
        retriever,
        _context(
            Sources(notes=workspace(brief(NOTE_ID))),
            message="결제 모듈 리팩터링 얘기가 어디서 나왔나요",
        ),
    )

    assert SEARCH_FAILED in block


async def test_사용자_id_가_없으면_승인_항목만_못_읽었다고_싣고_턴은_산다() -> None:
    """서버가 `requestedByUserId` 를 싣기 전 요청과 eval 경로는 표시 이름뿐입니다. 지식 조회를 만들 수
    없어도 회의록 목록은 실려야 하고 턴이 죽으면 안 됩니다."""
    knowledge = _Knowledge(KnowledgeItems(4, KnowledgeEntries((_approved(7),), False, None)))
    retriever = build_retriever(ContextKind.SCOPED, TURN, _deps(cast(Any, knowledge)))
    ctx = _context(Sources(notes=workspace()), project_ids=("0HZX2K7M9Q4AE",))
    ctx = replace(
        ctx,
        turn=replace(
            ctx.turn, workspace_id="0HZX2K7M9Q4AD", requested_by="이민형", requested_by_user_id=""
        ),
    )

    block = await _block(retriever, ctx)

    assert (
        "읽지 못했습니다: INVALID_REQUEST" in block,
        "워크스페이스 노트 목록" in block,
        knowledge.asked,
    ) == (
        True,
        True,
        [],
    )
