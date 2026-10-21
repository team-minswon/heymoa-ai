"""구조화 출력 스키마가 게이트웨이의 strict JSON schema 에 그대로 받아들여지는지 봅니다.

enum 필드에 `Field(description=…)` 을 달면 pydantic 이 `$ref` 옆에 `description` 을 붙이고, OpenAI 는
`$ref` 옆의 키워드를 `invalid_json_schema` 로 거절합니다. 회의 관계 생성이 운영에서 그렇게 전부
실패했습니다(APP-579). 이 검사가 있어야 새 출력 모델이 같은 길로 못 갑니다.
"""

from typing import Any

import pytest
from pydantic import BaseModel

from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkHereDto,
    AgendaLinkInputDto,
    AgendaSketchDto,
)
from heymoa.infrastructure.agent.agendas.model_io import SettleOutput
from heymoa.infrastructure.agent.analysis.meeting_links import (
    agenda_link_output,
    link_candidate_output,
)
from heymoa.infrastructure.agent.analysis.outputs.assignment import AssignmentOutput
from heymoa.infrastructure.agent.analysis.outputs.prose import MeetingOverviewOutput, prose_output
from heymoa.infrastructure.agent.analysis.outputs.relation_pairs import relation_pair_output
from heymoa.infrastructure.agent.chatbot.explorers.report import ReportOutput
from heymoa.infrastructure.agent.live.link.relate_checks import RelateChecks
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
        RawOutput,
        ReportOutput,
        Plan,
        prose_output(3),
        MeetingOverviewOutput,
        link_candidate_output(3, 4),
        agenda_link_output(
            AgendaLinkInputDto(
                (AgendaLinkHereDto(AgendaSketchDto("이번", ()), (0, 1, 2)),) * 2,
                (AgendaSketchDto("이전", ()),) * 3,
            )
        ),
        relation_pair_output(2),
        RelateChecks,
    ],
)
def test_출력_스키마의_참조_옆에_키워드가_없습니다(schema: type[BaseModel]) -> None:
    assert _ref_siblings(schema.model_json_schema()) == []


def test_관계_판정_출력은_번호와_근거와_판정만_요구합니다() -> None:
    check = RelateChecks.model_json_schema()["$defs"]["RelateCheck"]
    assert (set(check["properties"]), set(check["required"])) == (
        {"number", "basis", "verdict"},
        {"number", "basis", "verdict"},
    )


@pytest.mark.parametrize(
    ("schema", "definition", "field"),
    [(SettleOutput, "MemberOutput", "p"), (RelateChecks, "RelateCheck", "number")],
)
def test_번호_필드는_enum_없는_문자열이라_입력_개수에_묶이지_않습니다(
    schema: type[BaseModel], definition: str, field: str
) -> None:
    """번호를 enum 으로 고정하면 상한보다 긴 입력의 뒤쪽 번호를 모델이 아예 못 냅니다."""
    prop = schema.model_json_schema()["$defs"][definition]["properties"][field]
    assert (prop.get("type"), "enum" in prop) == ("string", False)
