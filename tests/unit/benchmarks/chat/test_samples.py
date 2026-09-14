"""채팅 벤치마크 샘플 케이스가 읽히고, 승인 지식 대역 응답이 서버 본문 모양을 지키는지입니다.

**대역 응답이 서버 모양을 어기면 도구는 조회 실패(`INVALID_RESPONSE`)로 끝나** 케이스가 재려던
홉 탐색·전역 조회를 아무것도 재지 못합니다. 실행에서야 드러나지 않게 여기서 막습니다.
"""

import json
from pathlib import Path

import pytest
from pydantic import BaseModel

from benchmarks.chat.cases import KnowledgeStub, build_case
from heymoa.infrastructure.server.schemas.knowledge_graph import KnowledgeGraphBody
from heymoa.infrastructure.server.schemas.knowledge_summary import KnowledgeSummaryBody
from heymoa.infrastructure.server.schemas.project_knowledge import (
    KnowledgeItemBody,
    KnowledgeItemsBody,
)
from tests.paths import DATASETS

_BODIES: dict[str, type[BaseModel]] = {
    "items": KnowledgeItemsBody,
    "relations": KnowledgeGraphBody,
    "concept-summary": KnowledgeSummaryBody,
}


def _chat_cases() -> list[Path]:
    """샘플 중 턴을 가진 채팅 케이스 JSON 입니다."""
    return [
        path
        for path in sorted((DATASETS / "samples").glob("*/*.json"))
        if "turns" in json.loads(path.read_text(encoding="utf-8"))
    ]


def _body_of(stub: KnowledgeStub) -> type[BaseModel]:
    if stub.path.startswith("items/"):
        return KnowledgeItemBody
    return _BODIES[stub.path]


@pytest.mark.parametrize("path", _chat_cases(), ids=lambda path: f"{path.parent.name}/{path.stem}")
def test_채팅_케이스가_읽힌다(path: Path) -> None:
    case = build_case(json.loads(path.read_text(encoding="utf-8")))

    assert case.turns


@pytest.mark.parametrize("path", _chat_cases(), ids=lambda path: f"{path.parent.name}/{path.stem}")
def test_승인_지식_대역_응답이_서버_본문_모양이다(path: Path) -> None:
    case = build_case(json.loads(path.read_text(encoding="utf-8")))

    for stub in case.knowledge:
        if stub.status == 200:
            _body_of(stub).model_validate(stub.data)
        else:
            assert (stub.data, stub.error_code is not None) == (None, True)
