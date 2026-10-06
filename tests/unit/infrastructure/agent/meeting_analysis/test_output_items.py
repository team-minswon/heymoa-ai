"""회의 뒤 분석 호출의 출력이 스키마를 어긴 항목만 버리고 나머지로 성공하는지 봅니다(APP-781).

봉투(목록 칸·스칼라 칸)는 그대로 엄격합니다. 항목이 전부 틀리면 지금처럼 호출 전체가 실패합니다.
"""

from typing import Any

import pytest
from pydantic import ValidationError

from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.infrastructure.agent.analysis.outputs.assignment import AssignmentOutput
from heymoa.infrastructure.agent.analysis.outputs.items import ItemListOutput
from heymoa.infrastructure.agent.analysis.outputs.project_relation import ProjectRelationOutput

_ASSIGNMENT = {
    "action_item": 1,
    "assignee": None,
    "due": None,
    "citations": [1],
}
_PROJECT_LINK = {
    "source": "D1",
    "target": 1,
    "judgment": "PROPOSED",
    "reason": "구체화합니다",
    "conditions": None,
    "citations": [1],
}


def _project_relations(**relations: list[object]) -> dict[str, Any]:
    empty: dict[str, Any] = {kind.value.lower(): [] for kind in ProjectRelationKind}
    return {**empty, **relations, "task_changes": []}


_CASES: list[tuple[type[ItemListOutput], str, Any, object, object]] = [
    (
        AssignmentOutput,
        "assignments",
        lambda *items: {"assignments": list(items)},
        _ASSIGNMENT,
        {**_ASSIGNMENT, "citations": ["첫 발화"]},
    ),
    (
        ProjectRelationOutput,
        "refines",
        lambda *items: _project_relations(refines=list(items)),
        _PROJECT_LINK,
        {**_PROJECT_LINK, "judgment": "MAYBE"},
    ),
]


@pytest.mark.parametrize(("schema", "field", "payload", "valid", "invalid"), _CASES)
def test_스키마를_어긴_항목_하나만_버리고_나머지로_성공합니다(
    schema: type[ItemListOutput], field: str, payload: Any, valid: object, invalid: object
) -> None:
    output = schema.model_validate(payload(valid, invalid, valid))
    assert (len(getattr(output, field)), output.rejected_fields()) == (2, (field,))


@pytest.mark.parametrize(("schema", "field", "payload", "valid", "invalid"), _CASES)
def test_항목이_전부_틀리면_지금처럼_호출이_실패합니다(
    schema: type[ItemListOutput], field: str, payload: Any, valid: object, invalid: object
) -> None:
    with pytest.raises(ValidationError):
        schema.model_validate(payload(invalid, invalid))


def test_버린_담당_기한은_초안에_수로_남습니다() -> None:
    drafts = AssignmentOutput.model_validate(
        {"assignments": [_ASSIGNMENT, {**_ASSIGNMENT, "due": 3}]}
    ).to_drafts()
    assert (len(drafts.items), drafts.rejected) == (1, 1)


def test_버린_프로젝트_관계는_초안에_수로_남습니다() -> None:
    drafts = ProjectRelationOutput.model_validate(
        _project_relations(refines=[_PROJECT_LINK, {**_PROJECT_LINK, "target": "P1"}])
    ).to_drafts()
    assert (len(drafts.relations), drafts.rejected) == (1, 1)


def test_봉투의_칸이_빠지면_지금처럼_호출이_실패합니다() -> None:
    with pytest.raises(ValidationError):
        ProjectRelationOutput.model_validate({"relations": [_PROJECT_LINK]})
