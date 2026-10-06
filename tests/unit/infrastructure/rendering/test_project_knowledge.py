import json
import logging
from datetime import date

import pytest

from heymoa.application.dto.assignee import PersonAssigneeDto, SpeakerLabelAssigneeDto
from heymoa.application.dto.knowledge_summary import (
    KnowledgeStatementDto,
    KnowledgeSummaryDto,
    KnowledgeSummaryResultDto,
)
from heymoa.application.dto.meeting_analysis.input import ParticipantKind
from heymoa.application.dto.project_analysis.input import (
    ApprovedEvidenceDto,
    ApprovedItemDto,
    ApprovedReferenceDto,
    ApprovedRelationDto,
)
from heymoa.application.dto.project_analysis.summary import ApprovedSourceDto, DescriptionSourceDto
from heymoa.application.dto.project_knowledge import (
    KnowledgeEntriesDto,
    KnowledgeItemDto,
    KnowledgeItemsDto,
    KnowledgeReadError,
    KnowledgeReadFailure,
    KnowledgeRelationDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.chat.chat_references import ChatReferences, KnowledgeHandle
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.rendering import notes
from heymoa.infrastructure.rendering.project_knowledge import (
    failure_text,
    index,
    index_unavailable,
    render_item,
    render_items,
    render_summary,
    tasks,
    tasks_unavailable,
)
from tests.factories.notes import brief, workspace

PROJECT = "0HZX2K7M9Q4AE"


def _items(value: KnowledgeItemsDto, limit: int, references: ChatReferences | None = None) -> str:
    return render_items(value, PROJECT, limit, references or ChatReferences())


def _item(value: KnowledgeItemDto, limit: int) -> str:
    return render_item(value, PROJECT, limit, ChatReferences())


def item(number: int, content: str = "승인한 내용") -> ApprovedItemDto:
    return ApprovedItemDto(
        ApprovedReferenceDto(Tsid(number), 1),
        ProposalKind.DECISION,
        content,
        True,
        None,
        None,
        None,
        (),
    )


def test_잘린_목록은_실제_보여준_마지막_번호로_이어집니다() -> None:
    values = tuple(item(i) for i in range(1, 5))
    result = KnowledgeItemsDto(7, KnowledgeEntriesDto(values, False, None))
    references = ChatReferences()
    full = _items(result, 10000, references)
    body = json.loads(_items(result, len(full) - 1, references))
    assert len(body["items"]["items"]) == 3
    assert body["items"]["next_after"] == "K3"
    assert body["items"]["has_more"] is True
    assert references.items.item_at("K3") == KnowledgeHandle(
        PROJECT, 7, ApprovedReferenceDto(Tsid(3), 1)
    )


def test_한_항목이_예산을_넘으면_빈_성공을_반환하지_않습니다() -> None:
    result = KnowledgeItemsDto(7, KnowledgeEntriesDto((item(1, "본문" * 2000),), False, None))
    with pytest.raises(KnowledgeReadError, match="ITEM_TOO_LARGE"):
        _items(result, 1000)


def test_상세_근거를_줄여도_생략_관계와_실제_다음_위치를_보존합니다() -> None:
    evidence = tuple(
        ApprovedEvidenceDto(Tsid(i), Tsid(10), Tsid(20 + i), "전사" * 100) for i in range(1, 4)
    )
    value = KnowledgeItemDto(3, item(9), None, KnowledgeEntriesDto(evidence, False, None))
    full = _item(value, 10000)
    body = json.loads(_item(value, len(full) - 1))
    assert body["relations"] is None
    assert len(body["evidence"]["items"]) == 2
    assert body["evidence"]["next_after"] == "E2"
    assert body["evidence"]["has_more"] is True


def test_상세_항목_본문을_몰래_자르지_않습니다() -> None:
    value = KnowledgeItemDto(3, item(9, "본문" * 2000), None, None)
    with pytest.raises(KnowledgeReadError, match="ITEM_TOO_LARGE"):
        _item(value, 1000)


@pytest.mark.parametrize("budget", [1800, 2400])
def test_양쪽_상세_페이지를_줄여도_각각_마지막_표시_ID에서_이어집니다(budget: int) -> None:
    relations = tuple(
        KnowledgeRelationDto(
            ApprovedRelationDto(
                Tsid(i),
                item(9).reference,
                item(10).reference,
                "FUTURE_KIND",
                "조건부 관계",
                7,
                "이유" * 70,
                (),
                "승인 당시 조건",
            ),
            False,
        )
        for i in range(1, 5)
    )
    evidence = tuple(
        ApprovedEvidenceDto(Tsid(i), Tsid(10), Tsid(20 + i), "전사" * 70) for i in range(11, 15)
    )
    value = KnowledgeItemDto(
        3,
        item(9),
        KnowledgeEntriesDto(relations, True, Tsid(4)),
        KnowledgeEntriesDto(evidence, True, Tsid(14)),
    )
    body = json.loads(_item(value, budget))
    actual = {
        name: (len(body[name]["items"]) > 0, body[name]["has_more"], body[name]["next_after"])
        for name in ("relations", "evidence")
    }
    assert actual == {
        "relations": (True, True, body["relations"]["items"][-1]["number"]),
        "evidence": (True, True, body["evidence"]["items"][-1]["number"]),
    }


def test_색인은_번호_kind_내용을_한_줄에_싣고_다음_페이지를_알린다() -> None:
    """revision 과 승인 버전은 모델이 판단할 값이 아니라 표에 숨고, 모델은 번호만 옮깁니다."""
    value = KnowledgeItemsDto(7, KnowledgeEntriesDto((item(1),), True, Tsid(1)))
    references = ChatReferences()

    text = index(PROJECT, value, references)

    assert (
        "- [K1] [DECISION] 승인한 내용" in text,
        "project=P1, after=K1" in text,
        references.items.item_at("K1"),
    ) == (True, True, KnowledgeHandle(PROJECT, 7, ApprovedReferenceDto(Tsid(1), 1)))


def test_색인이_잘렸으면_절_머리에서_일부라고_밝히고_이어_읽는_법을_알린다() -> None:
    """목록 끝의 한 줄은 모델이 지나쳐 「없다」고 답했습니다(long-knowledge-refund-limit)."""
    value = KnowledgeItemsDto(7, KnowledgeEntriesDto((item(1), item(2)), True, Tsid(2)))

    lines = index(PROJECT, value, ChatReferences()).splitlines()

    assert lines[1] == (
        "(일부입니다 — 앞 2개만 읽었고 더 있습니다. 여기 없다고 없는 것이 아니니, "
        "찾는 것이 없으면 project_knowledge_read 에 project=P1, after=K2 로 이어 읽습니다)"
    )


def task(
    number: int,
    status: TaskStatus = TaskStatus.OPEN,
    assignee: PersonAssigneeDto | SpeakerLabelAssigneeDto | None = None,
    due: date | None = None,
) -> ApprovedItemDto:
    return ApprovedItemDto(
        ApprovedReferenceDto(Tsid(number), 1),
        ProposalKind.ACTION_ITEM,
        f"할 일 {number}",
        True,
        status,
        assignee,
        due,
        (),
    )


def test_할_일_줄은_담당_기한_상태를_회의록_경로와_같은_모양으로_싣는다() -> None:
    person = PersonAssigneeDto(ParticipantKind.USER, Tsid(9), "이상호 멘토님")
    value = KnowledgeItemsDto(
        7, KnowledgeEntriesDto((task(3, assignee=person, due=date(2026, 9, 23)),), False, None)
    )

    text = index(PROJECT, value, ChatReferences())

    assert "- [K1] [ACTION_ITEM] 할 일 3 (담당 이상호 멘토님, 기한 2026-09-23, 진행 중)" in text


def test_한_사람으로_안_풀린_담당은_화자_라벨로_쓰고_없는_칸은_뺀다() -> None:
    label = SpeakerLabelAssigneeDto(Tsid(5), "A")
    value = KnowledgeItemsDto(
        7,
        KnowledgeEntriesDto(
            (task(1, TaskStatus.COMPLETED, label), task(2, TaskStatus.CANCELLED), item(4)),
            False,
            None,
        ),
    )

    lines = index(PROJECT, value, ChatReferences()).splitlines()[1:]

    assert lines == [
        "- [K1] [ACTION_ITEM] 할 일 1 (담당 화자 A, 완료)",
        "- [K2] [ACTION_ITEM] 할 일 2 (취소)",
        "- [K3] [DECISION] 승인한 내용",
    ]


def test_할_일_절은_섞인_목록에서_할_일만_진행_중_완료_취소_순으로_싣는다() -> None:
    """옛 서버는 kind 를 무시하고 섞인 목록을 줍니다. 번호표는 상세 도구로 이어집니다."""
    value = KnowledgeItemsDto(
        7,
        KnowledgeEntriesDto(
            (
                task(1, TaskStatus.CANCELLED),
                item(2),
                task(3, TaskStatus.COMPLETED),
                task(4, TaskStatus.OPEN),
            ),
            False,
            None,
        ),
    )
    references = ChatReferences()

    text = tasks(PROJECT, value, references)

    assert (
        text.splitlines(),
        references.items.item_at("K1"),
    ) == (
        [
            "# 선택 프로젝트 [P1] 의 할 일",
            "- [K1] [ACTION_ITEM] 할 일 4 (진행 중)",
            "- [K2] [ACTION_ITEM] 할 일 3 (완료)",
            "- [K3] [ACTION_ITEM] 할 일 1 (취소)",
        ],
        KnowledgeHandle(PROJECT, 7, ApprovedReferenceDto(Tsid(4), 1)),
    )


def test_할_일_절이_넘치면_목록_도구로_이어_읽으라고_알리고_없으면_없다고_한다() -> None:
    references = ChatReferences()
    more = tasks(
        PROJECT, KnowledgeItemsDto(7, KnowledgeEntriesDto((task(1),), True, Tsid(1))), references
    )
    empty = tasks(
        PROJECT, KnowledgeItemsDto(7, KnowledgeEntriesDto((item(2),), False, None)), references
    )
    failed = tasks_unavailable(PROJECT, KnowledgeReadFailure.UNAVAILABLE, references)

    assert (
        "project_knowledge_read 에 project=P1, after=K1" in more,
        "할 일이 없습니다" in empty,
        failed.splitlines(),
    ) == (
        True,
        True,
        [
            "# 선택 프로젝트 [P1] 의 할 일",
            f"(읽지 못했습니다: {failure_text(KnowledgeReadFailure.UNAVAILABLE)})",
        ],
    )


def test_할_일을_뺀_색인은_할_일만_있을_때_없다고_하지_않는다() -> None:
    value = KnowledgeItemsDto(7, KnowledgeEntriesDto((task(1), item(2)), False, None))

    kept = index(PROJECT, value, ChatReferences(), without_tasks=True)
    only = index(
        PROJECT,
        KnowledgeItemsDto(7, KnowledgeEntriesDto((task(1),), False, None)),
        ChatReferences(),
        without_tasks=True,
    )

    assert (kept.splitlines()[1:], "아직 없습니다" in only, "「할 일」" in only) == (
        ["- [K1] [DECISION] 승인한 내용"],
        False,
        True,
    )


def test_빈_승인본은_없다고_말하고_실패는_못_읽었다고_말한다() -> None:
    references = ChatReferences()
    empty = index(PROJECT, KnowledgeItemsDto(7, KnowledgeEntriesDto((), False, None)), references)
    failed = index_unavailable(PROJECT, KnowledgeReadFailure.ACCESS_DENIED, references)

    assert ("아직 없습니다" in empty, "읽지 못했습니다: ACCESS_DENIED" in failed) == (True, True)


def test_예산에_밀려_뺀_건수를_관측에_남긴다(caplog: pytest.LogCaptureFixture) -> None:
    """서버는 줬는데 모델은 못 본 항목입니다. 상시로 뜨면 예산이나 페이지 크기를 봐야 합니다."""
    values = tuple(item(i) for i in range(1, 5))
    result = KnowledgeItemsDto(7, KnowledgeEntriesDto(values, False, None))
    full = _items(result, 10000)
    caplog.set_level(logging.INFO, logger="heymoa.infrastructure.observability.project_knowledge")

    _items(result, len(full) - 1)

    assert "rendering=items dropped=1" in caplog.text


def test_승인_근거의_회의록도_노트_목록과_같은_번호를_받는다() -> None:
    """근거의 `note_id` 는 `Tsid` 이고 목록은 문자열입니다. 표기를 안 맞추면 같은 회의록이
    목록에서는 `N2`, 근거에서는 새 번호로 실려 모델이 둘을 다른 회의로 읽습니다."""
    references = ChatReferences()
    note_id = str(Tsid(2))
    evidence = ApprovedEvidenceDto(Tsid(1), Tsid(2), Tsid(3), "배포는 목요일에 합니다")
    value = KnowledgeItemDto(3, item(9), None, KnowledgeEntriesDto((evidence,), False, None))

    listed = notes.index(workspace(brief("0NOTE00000001"), brief(note_id)), references)
    body = json.loads(render_item(value, PROJECT, 10000, references))

    assert ("- [N2] " in listed, body["evidence"]["items"][0]["note"]) == (True, "N2")


def test_예산_안에_다_실으면_잘림을_남기지_않는다(caplog: pytest.LogCaptureFixture) -> None:
    """잘림 지표가 상시로 뜨면 예산을 다시 잡습니다. 안 자른 렌더가 그 신호를 내면 안 됩니다."""
    result = KnowledgeItemsDto(
        7, KnowledgeEntriesDto(tuple(item(i) for i in range(1, 5)), False, None)
    )
    caplog.set_level(logging.INFO, logger="heymoa.infrastructure.observability.project_knowledge")

    _items(result, 10000)

    assert "승인 지식 렌더 잘림" not in caplog.text


def test_요약의_승인_출처도_번호를_받아_상세로_이어진다() -> None:
    """요약이 인용한 항목이 사전 색인에 없어도 상세 도구가 받는 K 번호로 나가야 합니다."""
    approved = ApprovedSourceDto(ApprovedReferenceDto(Tsid(9), 2), (Tsid(21),))
    summary = KnowledgeSummaryDto(
        Tsid(100),
        2,
        4,
        "SUCCEEDED",
        None,
        KnowledgeSummaryResultDto(
            Tsid(1),
            Tsid(2),
            Tsid(3),
            "input-version",
            1,
            3,
            "승인본 기준",
            (
                KnowledgeStatementDto(
                    "PURPOSE_SCOPE", "목적", "설명", (approved, DescriptionSourceDto(1))
                ),
            ),
        ),
        True,
    )
    references = ChatReferences()

    body = json.loads(render_summary(summary, PROJECT, 10000, references))
    sources = body["result"]["statements"][0]["sources"]

    assert (sources[0]["item"], sources[1], references.items.item_at("K1")) == (
        "K1",
        {"type": "DESCRIPTION", "revision": 1},
        KnowledgeHandle(PROJECT, 3, ApprovedReferenceDto(Tsid(9), 2)),
    )


def test_이유와_근거가_빈_관계는_그_칸을_싣지_않습니다() -> None:
    """회의에서 확정된 관계는 이유가 없고 근거가 비어 있습니다. 근거는 양 끝 항목의 것을 봅니다."""
    unexplained = ApprovedRelationDto(
        Tsid(30), item(9).reference, item(8).reference, "REFINES", "보강", 1, None, ()
    )
    relations = KnowledgeEntriesDto((KnowledgeRelationDto(unexplained, True),), False, None)
    body = json.loads(_item(KnowledgeItemDto(3, item(9), relations, None), 10000))
    assert {"reason", "evidence"} & body["relations"]["items"][0].keys() == set()


def _fitting(full: str, more: bool, limit: int) -> str | None:
    """다 실은 목록에서 뒤를 하나씩 빼 가며 처음으로 `limit` 안에 드는 글입니다."""
    units = json.loads(full)["items"]["items"]
    for count in range(len(units), 0, -1):
        shortened = count < len(units) or more
        text = json.dumps(
            {
                "items": {
                    "items": units[:count],
                    "has_more": shortened,
                    "next_after": units[count - 1]["number"] if shortened else None,
                }
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        if len(text) <= limit:
            return text
    return None


@pytest.mark.parametrize("more", [False, True])
def test_예산에_맞춘_목록은_뒤에서_하나씩_빼_본_결과와_같습니다(more: bool) -> None:
    items = tuple(item(number, "내용" * number) for number in range(1, 8))
    value = KnowledgeItemsDto(
        3, KnowledgeEntriesDto(items, more, items[-1].reference.id if more else None)
    )
    full = _items(value, 100_000)
    for limit in range(len(full) + 1):
        expected = _fitting(full, more, limit)
        if expected is None:
            with pytest.raises(KnowledgeReadError):
                _items(value, limit)
        else:
            assert _items(value, limit) == expected
