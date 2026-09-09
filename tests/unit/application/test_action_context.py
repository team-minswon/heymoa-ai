import asyncio
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

import pytest

from heymoa.application.dto.action_context import (
    ActionContext,
    ActionContextQuery,
    ActionSegmentBinding,
)
from heymoa.application.dto.meeting_analysis.input import (
    MeetingSpeaker,
    MeetingUtterance,
    OriginalCitation,
)
from heymoa.application.dto.meeting_analysis.review import ReviewItem, ReviewReference
from heymoa.application.dto.project_knowledge import (
    KnowledgeReader,
    KnowledgeReadError,
    KnowledgeReadFailure,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.action_context import ReadActionContext
from heymoa.domain.value_objects.change import CitationRole
from heymoa.domain.value_objects.proposal import ProposalKind


@pytest.fixture
def context() -> ActionContext:
    item = ReviewItem(
        ReviewReference(Tsid(3), 3),
        ProposalKind.ACTION_ITEM,
        "내일까지 검토할 담당자는 미정입니다",
        True,
        (OriginalCitation(Tsid(4), CitationRole.SUPPORTS),),
    )
    return ActionContext(
        project_id=Tsid(1),
        note_id=Tsid(2),
        item=item,
        utterances=(MeetingUtterance(Tsid(4), 80, "제가 내일까지 검토하겠습니다", "speaker-1"),),
        speakers=(MeetingSpeaker("speaker-1", None),),
        history=(replace(item, reference=ReviewReference(Tsid(3), 1)),),
        meeting_time=datetime(2026, 9, 9, tzinfo=UTC),
        truncated=True,
    )


@pytest.fixture
def query() -> ActionContextQuery:
    return ActionContextQuery(
        reader=KnowledgeReader(Tsid(10), Tsid(11)),
        project_id=Tsid(1),
        note_id=Tsid(2),
        target=ReviewReference(Tsid(3), 3),
        surrounding_segments=2,
        max_segments=3,
        max_history=2,
        max_characters=200,
    )


class Reader:
    def __init__(self, context: ActionContext) -> None:
        self.context = context
        self.calls: list[ActionContextQuery] = []

    async def read(self, query: ActionContextQuery) -> ActionContext:
        self.calls.append(query)
        return self.context


@pytest.mark.parametrize(
    "limit",
    [
        {"surrounding_segments": -1},
        {"surrounding_segments": 21},
        {"max_segments": 0},
        {"max_segments": 101},
        {"max_history": 0},
        {"max_characters": 0},
        {"max_characters": 100_001},
    ],
)
def test_계약_상한을_넘는_읽기_요청은_만들지_않습니다(
    query: ActionContextQuery, limit: dict[str, Any]
) -> None:
    with pytest.raises(ValueError):
        replace(query, **limit)


@pytest.mark.parametrize(
    "kind", [kind for kind in ProposalKind if kind is not ProposalKind.ACTION_ITEM]
)
def test_다른_종류는_액션_재분석_문맥으로_받지_않습니다(
    context: ActionContext, kind: ProposalKind
) -> None:
    with pytest.raises(ValueError, match="액션 아이템"):
        replace(context, item=replace(context.item, kind=kind))


def test_제외된_액션은_재분석하지_않습니다(context: ActionContext) -> None:
    with pytest.raises(ValueError, match="액션 아이템"):
        replace(context, item=replace(context.item, included=False))


@pytest.mark.parametrize("missing", [True, False])
def test_직접_근거가_없거나_읽기에서_누락되면_실패합니다(
    context: ActionContext, missing: bool
) -> None:
    with pytest.raises(ValueError, match="직접 근거"):
        replace(context, utterances=()) if missing else replace(
            context, item=replace(context.item, citations=())
        )


@pytest.mark.parametrize("references", [((3, 2), (3, 1)), ((3, 1), (3, 1)), ((3, 3),), ((9, 1),)])
def test_다른_항목과_현재판_중복_역순_이력을_거절합니다(
    context: ActionContext, references: tuple[tuple[int, int], ...]
) -> None:
    history = tuple(
        replace(context.item, reference=ReviewReference(Tsid(item_id), revision))
        for item_id, revision in references
    )
    with pytest.raises(ValueError, match="이전 revision"):
        replace(context, history=history)


def test_시간대_없는_시각으로_상대_기한을_해석하지_않습니다(context: ActionContext) -> None:
    with pytest.raises(ValueError, match="시간대"):
        replace(context, meeting_time=datetime(2026, 9, 9))


@pytest.mark.parametrize("field", ["project_id", "note_id", "target"])
async def test_다른_범위나_revision의_응답은_충돌입니다(
    context: ActionContext, query: ActionContextQuery, field: str
) -> None:
    changed = {
        "project_id": replace(query, project_id=Tsid(90)),
        "note_id": replace(query, note_id=Tsid(90)),
        "target": replace(query, target=ReviewReference(Tsid(3), 4)),
    }[field]
    with pytest.raises(KnowledgeReadError, match="CONFLICT"):
        await ReadActionContext(Reader(context)).read(changed)


@pytest.mark.parametrize("budget", ["max_segments", "max_history", "max_characters"])
async def test_응답이_읽기_한도를_넘으면_잘라서_성공으로_바꾸지_않습니다(
    context: ActionContext, query: ActionContextQuery, budget: str
) -> None:
    context = replace(
        context,
        utterances=context.utterances + (MeetingUtterance(Tsid(5), 81, "동의합니다", None),),
        history=(context.history or ())
        + (replace(context.item, reference=ReviewReference(Tsid(3), 2)),),
    )
    limited = {
        "max_segments": replace(query, max_segments=1),
        "max_history": replace(query, max_history=1),
        "max_characters": replace(
            query,
            max_characters=len(
                "내일까지 검토할 담당자는 미정입니다" * 3 + "제가 내일까지 검토하겠습니다동의합니다"
            )
            - 1,
        ),
    }[budget]
    with pytest.raises(KnowledgeReadError, match="INPUT_TOO_LARGE"):
        await ReadActionContext(Reader(context)).read(limited)


async def test_정확한_한도에서_미확정_화자_시각과_생략_표시를_보존합니다(
    context: ActionContext, query: ActionContextQuery
) -> None:
    context = replace(context, meeting_time=None)
    result = await ReadActionContext(Reader(context)).read(
        replace(
            query,
            max_segments=1,
            max_history=1,
            max_characters=len(
                "내일까지 검토할 담당자는 미정입니다" * 2 + "제가 내일까지 검토하겠습니다"
            ),
        )
    )
    assert (
        result.speakers[0].name,
        result.meeting_time,
        result.truncated,
        result.item.content,
    ) == (None, None, True, "내일까지 검토할 담당자는 미정입니다")


async def test_생략된_문맥을_전체_전사_재조회로_자동_확장하지_않습니다(
    context: ActionContext, query: ActionContextQuery
) -> None:
    reader = Reader(context)
    await ReadActionContext(reader).read(query)
    assert reader.calls == [query]


async def test_제공할_수_없는_수정_이력을_확인된_빈_이력으로_바꾸지_않습니다(
    context: ActionContext, query: ActionContextQuery
) -> None:
    context = replace(context, history=None)
    result = await ReadActionContext(Reader(context)).read(
        replace(
            query,
            max_history=1,
            max_characters=len("내일까지 검토할 담당자는 미정입니다제가 내일까지 검토하겠습니다"),
        )
    )
    assert result.history is None


@pytest.mark.parametrize(
    "error", [KnowledgeReadError(KnowledgeReadFailure.ACCESS_DENIED), asyncio.CancelledError()]
)
async def test_조회_실패와_취소는_빈_문맥으로_은폐하지_않습니다(
    query: ActionContextQuery, error: BaseException
) -> None:
    class FailingReader:
        async def read(self, query: ActionContextQuery) -> ActionContext:
            raise error

    with pytest.raises(type(error)) as raised:
        await ReadActionContext(FailingReader()).read(query)
    assert raised.value is error


@pytest.mark.parametrize("mode", ["missing", "duplicate", "order"])
def test_깨진_화자_참조와_전사_순서를_거절합니다(context: ActionContext, mode: str) -> None:
    with pytest.raises(ValueError):
        if mode == "missing":
            replace(context, speakers=())
        elif mode == "duplicate":
            replace(context, utterances=context.utterances * 2)
        else:
            replace(
                context,
                utterances=context.utterances + (MeetingUtterance(Tsid(5), 79, "먼저", None),),
            )


@pytest.mark.parametrize("user,name", [(Tsid(21), None), (None, "민수"), (Tsid(21), "민수")])
def test_참여자_없는_계정_이름_연결을_받지_않습니다(user: Tsid | None, name: str | None) -> None:
    with pytest.raises(ValueError, match="참여자 없는"):
        ActionSegmentBinding(Tsid(4), "speaker-1", True, None, user, name)


def test_연결된_참여자의_이름_없음을_익명_담당으로_받지_않습니다() -> None:
    with pytest.raises(ValueError, match="저장 이름"):
        ActionSegmentBinding(Tsid(4), "speaker-1", True, Tsid(11), Tsid(21), None)


def test_revision_없는_검토본_ID를_받지_않습니다(context: ActionContext) -> None:
    with pytest.raises(ValueError, match="함께"):
        replace(context, review_id=Tsid(7))


def test_ID_없는_검토본_revision을_받지_않습니다(context: ActionContext) -> None:
    with pytest.raises(ValueError, match="함께"):
        replace(context, review_revision=1)


def test_검토본_revision_0을_유효한_판단_기준으로_받지_않습니다(context: ActionContext) -> None:
    with pytest.raises(ValueError, match="양수"):
        replace(context, review_id=Tsid(7), review_revision=0)
