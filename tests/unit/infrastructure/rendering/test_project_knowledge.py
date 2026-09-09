import json

import pytest

from heymoa.application.dto.project_analysis.input import (
    ApprovedEvidence,
    ApprovedItem,
    ApprovedReference,
    ApprovedRelation,
)
from heymoa.application.dto.project_knowledge import (
    KnowledgeEntries,
    KnowledgeItem,
    KnowledgeItems,
    KnowledgeReadError,
    KnowledgeReadFailure,
    KnowledgeRelation,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.rendering.project_knowledge import (
    index,
    index_unavailable,
    render_item,
    render_items,
)


def item(number: int, content: str = "승인한 내용") -> ApprovedItem:
    return ApprovedItem(
        ApprovedReference(Tsid(number), 1),
        ProposalKind.DECISION,
        content,
        True,
        None,
        None,
        None,
        (),
    )


def test_잘린_목록은_실제_보여준_마지막_ID로_이어집니다() -> None:
    values = tuple(item(i) for i in range(1, 5))
    result = KnowledgeItems(7, KnowledgeEntries(values, False, None))
    full = render_items(result, 10000)
    rendered = render_items(result, len(full) - 1)
    body = json.loads(rendered)
    assert len(body["items"]["items"]) == 3
    assert body["items"]["next_after_id"] == str(Tsid(3))
    assert body["items"]["has_more"] is True and body["approval_version"] == 7


def test_한_항목이_예산을_넘으면_빈_성공을_반환하지_않습니다() -> None:
    result = KnowledgeItems(7, KnowledgeEntries((item(1, "본문" * 2000),), False, None))
    with pytest.raises(KnowledgeReadError, match="ITEM_TOO_LARGE"):
        render_items(result, 1000)


def test_상세_근거를_줄여도_생략_관계와_실제_다음_위치를_보존합니다() -> None:
    evidence = tuple(
        ApprovedEvidence(Tsid(i), Tsid(10), Tsid(20 + i), "전사" * 100) for i in range(1, 4)
    )
    value = KnowledgeItem(3, item(9), None, KnowledgeEntries(evidence, False, None))
    full = render_item(value, 10000)
    body = json.loads(render_item(value, len(full) - 1))
    assert body["relations"] is None
    assert len(body["evidence"]["items"]) == 2
    assert body["evidence"]["next_after_id"] == str(Tsid(2))
    assert body["evidence"]["has_more"] is True


def test_상세_항목_본문을_몰래_자르지_않습니다() -> None:
    value = KnowledgeItem(3, item(9, "본문" * 2000), None, None)
    with pytest.raises(KnowledgeReadError, match="ITEM_TOO_LARGE"):
        render_item(value, 1000)


@pytest.mark.parametrize("budget", [1800, 2400])
def test_양쪽_상세_페이지를_줄여도_각각_마지막_표시_ID에서_이어집니다(budget: int) -> None:
    relations = tuple(
        KnowledgeRelation(
            ApprovedRelation(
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
        ApprovedEvidence(Tsid(i), Tsid(10), Tsid(20 + i), "전사" * 70) for i in range(11, 15)
    )
    value = KnowledgeItem(
        3,
        item(9),
        KnowledgeEntries(relations, True, Tsid(4)),
        KnowledgeEntries(evidence, True, Tsid(14)),
    )
    body = json.loads(render_item(value, budget))
    actual = {
        name: (len(body[name]["items"]) > 0, body[name]["has_more"], body[name]["next_after_id"])
        for name in ("relations", "evidence")
    }
    assert actual == {
        "relations": (True, True, body["relations"]["items"][-1]["relation"]["id"]),
        "evidence": (True, True, body["evidence"]["items"][-1]["id"]),
    }


def test_색인은_id_revision_kind_내용을_한_줄에_싣고_다음_페이지를_알린다() -> None:
    value = KnowledgeItems(7, KnowledgeEntries((item(1),), True, Tsid(1)))

    text = index("0HZX2K7M9Q4AE", value)

    assert (
        f"- `{Tsid(1)}` (revision 1) [DECISION] 승인한 내용" in text,
        f"after_item_id={Tsid(1)}" in text,
    ) == (True, True)


def test_빈_승인본은_없다고_말하고_실패는_못_읽었다고_말한다() -> None:
    empty = index("0HZX2K7M9Q4AE", KnowledgeItems(7, KnowledgeEntries((), False, None)))
    failed = index_unavailable("0HZX2K7M9Q4AE", KnowledgeReadFailure.ACCESS_DENIED)

    assert ("아직 없습니다" in empty, "읽지 못했습니다: ACCESS_DENIED" in failed) == (True, True)
