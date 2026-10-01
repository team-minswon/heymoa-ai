"""구조화 출력 스키마가 게이트웨이의 strict JSON schema 에 그대로 받아들여지는지 봅니다.

enum 필드에 `Field(description=…)` 을 달면 pydantic 이 `$ref` 옆에 `description` 을 붙이고, OpenAI 는
`$ref` 옆의 키워드를 `invalid_json_schema` 로 거절합니다. 회의 관계 생성이 운영에서 그렇게 전부
실패했습니다(APP-579). 이 검사가 있어야 새 출력 모델이 같은 길로 못 갑니다.
"""

from typing import Any

import pytest
from pydantic import BaseModel

from heymoa.application.policies.meeting_analysis import SummaryLimits
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind
from heymoa.infrastructure.agent.analysis.agenda import (
    reading_output,
    reconciliation_output,
    segmentation_output,
    synthesis_output,
)
from heymoa.infrastructure.agent.analysis.outputs.assignment import AssignmentOutput
from heymoa.infrastructure.agent.analysis.outputs.meeting import (
    LINK_OUTPUTS,
    EvaluationOutput,
    RelationOutput,
)
from heymoa.infrastructure.agent.analysis.outputs.project_relation import (
    ProjectRelationOutput,
)
from heymoa.infrastructure.agent.analysis.outputs.project_summary import SummaryOutput
from heymoa.infrastructure.agent.analysis.outputs.summary import build_summary_output
from heymoa.infrastructure.agent.chatbot.explorers.report import Report
from heymoa.infrastructure.agent.live.model_io.output import RawOutput
from heymoa.infrastructure.tools.plan import Plan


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
        RelationOutput,
        AssignmentOutput,
        ProjectRelationOutput,
        EvaluationOutput,
        build_summary_output(
            SummaryLimits(
                max_lead_sentences=2,
                max_paragraph_sentences=6,
                max_sentence_characters=200,
                max_headline_characters=60,
                max_cluster_members=8,
                max_regenerations=1,
                merge_rejected_splits=True,
            )
        ),
        SummaryOutput,
        RawOutput,
        Report,
        Plan,
        segmentation_output(3),
        reading_output(3),
        synthesis_output(3, 2),
        reconciliation_output(3),
    ],
)
def test_출력_스키마의_참조_옆에_키워드가_없습니다(schema: type[BaseModel]) -> None:
    assert _ref_siblings(schema.model_json_schema()) == []


def test_관계_출력_클래스가_domain_정의와_같은_종류와_방향을_갖습니다() -> None:
    """칸 이름이 곧 끝점의 종류이므로 domain 정의가 바뀌면 여기서 먼저 깨져야 합니다."""
    assert {link.KIND: (link.SOURCE_KINDS, link.TARGET_KINDS) for link in LINK_OUTPUTS} == {
        kind: (kind.definition.sources, kind.definition.targets) for kind in MeetingRelationKind
    }
