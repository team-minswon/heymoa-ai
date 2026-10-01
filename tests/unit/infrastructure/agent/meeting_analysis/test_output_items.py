"""회의 뒤 분석 호출 넷의 출력이 스키마를 어긴 항목만 버리고 나머지로 성공하는지 봅니다(APP-781).

봉투(목록 칸·스칼라 칸)는 그대로 엄격합니다. 항목이 전부 틀리면 지금처럼 호출 전체가 실패합니다.
"""

from typing import Any

import pytest
from pydantic import ValidationError

from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind
from heymoa.infrastructure.agent.analysis.outputs.assignment import AssignmentOutput
from heymoa.infrastructure.agent.analysis.outputs.items import ItemListOutput
from heymoa.infrastructure.agent.analysis.outputs.meeting import EvaluationOutput, RelationOutput
from heymoa.infrastructure.agent.analysis.outputs.project_relation import ProjectRelationOutput

_EXECUTES = {
    "judgment": "PROPOSED",
    "reason": "결정을 실행합니다",
    "citations": [1],
    "decision": "D1",
    "action_item": "T1",
}
_ASSIGNMENT = {
    "action_item": 1,
    "assignee": None,
    "assignee_candidates": [],
    "due": None,
    "due_candidates": [],
    "citations": [1],
}
_PROJECT_LINK = {
    "source": "D1",
    "target": 1,
    "kind": "REFINES",
    "judgment": "PROPOSED",
    "reason": "구체화합니다",
    "conditions": None,
    "citations": [1],
}
_OBSERVATION = {
    "axis": "DECISION_CLARITY",
    "observation": "결정이 분명합니다",
    "suggestion": "기한을 붙이세요",
    "proposals": ["D1"],
    "citations": [1],
}


def _relations(*executes: object) -> dict[str, Any]:
    empty = (
        "contexts",
        "background",
        "resolves",
        "responds_to",
        "explains",
        "belongs_to",
        "reports_progress",
        "supports_decision",
    )
    return {"executes": list(executes), **{name: [] for name in empty}}


def _evaluation(*observations: object) -> dict[str, Any]:
    return {
        "observations": list(observations),
        "scope": "현재 회의",
        "criteria": "원본 근거",
        "unavailable_reason": None,
    }


_CASES: list[tuple[type[ItemListOutput], str, Any, object, object]] = [
    (RelationOutput, "executes", _relations, _EXECUTES, {**_EXECUTES, "judgment": "MAYBE"}),
    (
        AssignmentOutput,
        "assignments",
        lambda *items: {"assignments": list(items)},
        _ASSIGNMENT,
        {**_ASSIGNMENT, "citations": ["첫 발화"]},
    ),
    (
        ProjectRelationOutput,
        "relations",
        lambda *items: {"relations": list(items), "task_changes": []},
        _PROJECT_LINK,
        {**_PROJECT_LINK, "kind": "SUPERSEDES"},
    ),
    (EvaluationOutput, "observations", _evaluation, _OBSERVATION, {**_OBSERVATION, "axis": "TONE"}),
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


def test_버린_관계는_목록의_종류로_초안에_남습니다() -> None:
    drafts = RelationOutput.model_validate(
        _relations(_EXECUTES, {**_EXECUTES, "citations": "1"})
    ).to_drafts()
    assert (len(drafts.relations), drafts.rejected) == (1, (MeetingRelationKind.EXECUTES,))


def test_버린_담당_기한은_초안에_수로_남습니다() -> None:
    drafts = AssignmentOutput.model_validate(
        {"assignments": [_ASSIGNMENT, {**_ASSIGNMENT, "due": 3}]}
    ).to_drafts()
    assert (len(drafts.items), drafts.rejected) == (1, 1)


def test_버린_프로젝트_관계는_초안에_수로_남습니다() -> None:
    drafts = ProjectRelationOutput.model_validate(
        {"relations": [_PROJECT_LINK, {**_PROJECT_LINK, "target": "P1"}], "task_changes": []}
    ).to_drafts()
    assert (len(drafts.relations), drafts.rejected) == (1, 1)


def test_버린_평가_관찰은_초안에_수로_남습니다() -> None:
    drafts = EvaluationOutput.model_validate(
        _evaluation(_OBSERVATION, {**_OBSERVATION, "proposals": "D1"})
    ).to_drafts()
    assert (len(drafts.observations), drafts.rejected) == (1, 1)


def test_봉투의_칸이_빠지면_지금처럼_호출이_실패합니다() -> None:
    payload = _relations(_EXECUTES)
    del payload["contexts"]
    with pytest.raises(ValidationError):
        RelationOutput.model_validate(payload)
