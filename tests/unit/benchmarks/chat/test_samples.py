"""채팅 벤치마크 샘플 케이스가 읽히고, 승인 지식 대역 응답이 서버 본문 모양을 지키는지입니다.

**대역 응답이 서버 모양을 어기면 도구는 조회 실패(`INVALID_RESPONSE`)로 끝나** 케이스가 재려던
홉 탐색·전역 조회를 아무것도 재지 못합니다. 실행에서야 드러나지 않게 여기서 막습니다.
"""

import json
from pathlib import Path

from pydantic import BaseModel

from benchmarks.chat.cases import KnowledgeStub, build_case
from heymoa.infrastructure.server.schemas.knowledge.graph import KnowledgeGraphBody
from heymoa.infrastructure.server.schemas.knowledge.project_knowledge import (
    KnowledgeItemBody,
    KnowledgeItemsBody,
)
from tests.paths import DATASETS

_BODIES: dict[str, type[BaseModel]] = {
    "items": KnowledgeItemsBody,
    "relations": KnowledgeGraphBody,
}
_RETIRED = {"concept-summary"}
"""도구를 지워 더는 불리지 않는 경로입니다(APP-827). 옛 샘플의 대역은 남아 있어도 읽지 않습니다."""


def _chat_cases() -> list[Path]:
    """샘플 중 턴을 가진 채팅 케이스 JSON 입니다."""
    return [
        path
        for path in sorted((DATASETS / "samples").glob("*/*.json"))
        if "turns" in json.loads(path.read_text(encoding="utf-8"))
    ]


def test_채팅_케이스는_지워진_도구를_기대하지_않는다() -> None:
    stale = [
        f"{path.parent.parent.name}/{path.name}"
        for path in sorted((DATASETS / "samples").glob("*/expect/*.json"))
        if "project.knowledge_summary" in path.read_text(encoding="utf-8")
    ] + [
        f"{path.parent.name}/{path.stem}"
        for path in _chat_cases()
        for turn in build_case(json.loads(path.read_text(encoding="utf-8"))).turns
        if "project.knowledge_summary" in (*turn.tools, *turn.forbid, *turn.tool_args)
    ]

    assert stale == []


def _body_of(stub: KnowledgeStub) -> type[BaseModel]:
    if stub.path.startswith("items/"):
        return KnowledgeItemBody
    return _BODIES[stub.path]


def test_채팅_케이스가_읽히고_승인_지식_대역_응답이_서버_본문_모양이다() -> None:
    cases = _chat_cases()
    broken = [
        f"{path.parent.name}/{path.stem}: {error}" for path in cases if (error := _problem_of(path))
    ]

    assert (bool(cases), broken) == (True, [])


def _problem_of(path: Path) -> str:
    try:
        case = build_case(json.loads(path.read_text(encoding="utf-8")))
        if not case.turns:
            return "턴이 없습니다"
        for stub in case.knowledge:
            if stub.path in _RETIRED:
                continue
            if stub.status == 200:
                _body_of(stub).model_validate(stub.data)
            elif stub.data is not None or stub.error_code is None:
                return f"{stub.path} 실패 응답에 본문이 있거나 오류 코드가 없습니다"
    except (ValueError, KeyError) as error:
        return str(error)
    return ""
