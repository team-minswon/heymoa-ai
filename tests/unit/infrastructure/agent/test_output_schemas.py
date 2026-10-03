"""구조화 출력 스키마가 게이트웨이의 strict JSON schema 에 그대로 받아들여지는지 봅니다.

enum 필드에 `Field(description=…)` 을 달면 pydantic 이 `$ref` 옆에 `description` 을 붙이고, OpenAI 는
`$ref` 옆의 키워드를 `invalid_json_schema` 로 거절합니다. 회의 관계 생성이 운영에서 그렇게 전부
실패했습니다(APP-579). 이 검사가 있어야 새 출력 모델이 같은 길로 못 갑니다.
"""

from typing import Any

import pytest
from pydantic import BaseModel

from heymoa.application.dto.meeting_analysis.input import MeetingInputDto
from heymoa.application.dto.meeting_analysis.refinement import LinkInputDto, LinkPurpose
from heymoa.infrastructure.agent.analysis.agenda import (
    reading_output,
    reconciliation_output,
    segmentation_output,
    synthesis_output,
)
from heymoa.infrastructure.agent.analysis.outputs.assignment import AssignmentOutput
from heymoa.infrastructure.agent.analysis.outputs.meeting import EvaluationOutput
from heymoa.infrastructure.agent.analysis.outputs.project_relation import (
    ProjectRelationOutput,
)
from heymoa.infrastructure.agent.analysis.outputs.project_summary import SummaryOutput
from heymoa.infrastructure.agent.analysis.relation_links import link_output
from heymoa.infrastructure.agent.chatbot.explorers.report import ReportOutput
from heymoa.infrastructure.agent.live.model_io.output import RawOutput
from heymoa.infrastructure.tools.plan import Plan
from tests.unit.application.meeting_analysis.conftest import meeting

__all__ = ["meeting"]


def _ref_siblings(node: Any, path: str = "") -> list[str]:
    if isinstance(node, dict):
        found = [path] if "$ref" in node and len(node) > 1 else []
        return found + [x for k, v in node.items() for x in _ref_siblings(v, f"{path}/{k}")]
    if isinstance(node, list):
        return [x for i, v in enumerate(node) for x in _ref_siblings(v, f"{path}[{i}]")]
    return []


@pytest.mark.parametrize(
    "schema",
    [
        AssignmentOutput,
        ProjectRelationOutput,
        EvaluationOutput,
        SummaryOutput,
        RawOutput,
        ReportOutput,
        Plan,
        segmentation_output(3),
        reading_output(3),
        synthesis_output(3, 2),
        reconciliation_output(3),
    ],
)
def test_출력_스키마의_참조_옆에_키워드가_없습니다(schema: type[BaseModel]) -> None:
    assert _ref_siblings(schema.model_json_schema()) == []


def test_관계_다듬기_출력_스키마의_참조_옆에_키워드가_없습니다(meeting: MeetingInputDto) -> None:
    """부모 칸은 enum 과 null 을 함께 받습니다. 그 조합도 참조 옆에 키워드를 남기지 않아야 합니다."""
    proposals = meeting.current_items[:3]
    references = tuple(p.reference for p in proposals)
    call = LinkInputDto(meeting, LinkPurpose.REFINE, proposals, references, references)
    assert _ref_siblings(link_output(call).model_json_schema()) == []
