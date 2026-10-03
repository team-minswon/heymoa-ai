from dataclasses import replace

import pytest

from heymoa.application.dto.project_knowledge import (
    KnowledgeItemReadDto,
    KnowledgeItemsReadDto,
    KnowledgePageDto,
)
from heymoa.application.identifiers.tsid import Tsid


def test_목록_이어_읽기에_이전_승인_버전이_필요합니다() -> None:
    first = KnowledgeItemsReadDto(Tsid(1), None, KnowledgePageDto())
    with pytest.raises(ValueError, match="최초 승인 버전"):
        replace(first, page=KnowledgePageDto(after=Tsid(2)))
    following = replace(first, approval_version=0, page=KnowledgePageDto(after=Tsid(2)))
    assert following.approval_version == 0


@pytest.mark.parametrize("region", ["relations", "evidence"])
def test_한쪽_상세만_이어_읽어도_승인_버전이_필요합니다(region: str) -> None:
    page = KnowledgePageDto(after=Tsid(3))
    with pytest.raises(ValueError, match="최초 승인 버전"):
        KnowledgeItemReadDto(
            Tsid(1),
            Tsid(2),
            None,
            relations=page if region == "relations" else None,
            evidence=page if region == "evidence" else None,
        )


def test_관계와_근거의_이어_읽기_위치를_섞지_않습니다() -> None:
    read = KnowledgeItemReadDto(
        Tsid(1),
        Tsid(2),
        approval_version=7,
        relations=KnowledgePageDto(after=Tsid(3), limit=10),
        evidence=KnowledgePageDto(after=Tsid(4), limit=20),
    )
    following = replace(read, relations=None)
    assert following.evidence == KnowledgePageDto(after=Tsid(4), limit=20)
    assert following.relations is None
    assert following.approval_version == 7


@pytest.mark.parametrize("limit", [0, -1, 101])
def test_생략은_없는_페이지로_표현하고_조회_크기는_계약_안에_둡니다(limit: int) -> None:
    with pytest.raises(ValueError, match="1~100"):
        KnowledgePageDto(limit=limit)


def test_음수_승인_버전으로_처음부터_읽는_것도_거절합니다() -> None:
    with pytest.raises(ValueError, match="음수"):
        KnowledgeItemsReadDto(Tsid(1), -1, KnowledgePageDto())
