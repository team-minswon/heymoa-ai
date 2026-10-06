"""프로젝트 대비 출력이 관계 종류마다 칸을 두고, 그 종류가 받지 않는 출발 명제를 구조로 막는지 봅니다."""

from typing import Any

from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.infrastructure.agent.analysis.outputs.project_relation import ProjectRelationOutput


def _link(source: str) -> dict[str, Any]:
    return {
        "source": source,
        "target": 1,
        "judgment": "PROPOSED",
        "reason": "근거가 있습니다",
        "conditions": None,
        "citations": [1],
    }


def _output(**relations: list[dict[str, Any]]) -> dict[str, Any]:
    empty: dict[str, Any] = {kind.value.lower(): [] for kind in ProjectRelationKind}
    return {**empty, **relations, "task_changes": []}


def test_관계는_적힌_칸의_종류로_초안이_됩니다() -> None:
    drafts = ProjectRelationOutput.model_validate(_output(mentions=[_link("Q1")])).to_drafts()
    assert [(draft.kind, draft.source) for draft in drafts.relations] == [
        (ProjectRelationKind.MENTIONS, "Q1")
    ]


def test_그_종류가_받지_않는_출발도_호출을_깨지_않고_선별에_넘깁니다() -> None:
    """패턴을 강제하지 않는 제공자가 이슈 I1 에서 나가는 대체 하나만 내도 영역이 실패하지 않습니다."""
    drafts = ProjectRelationOutput.model_validate(_output(replaces=[_link("I1")])).to_drafts()
    assert ([draft.source for draft in drafts.relations], drafts.rejected) == (["I1"], 0)


def test_스키마는_칸마다_받는_출발_종류를_패턴으로_싣습니다() -> None:
    schema = ProjectRelationOutput.model_json_schema()
    assert schema["$defs"]["ReplacesOutput"]["properties"]["source"]["pattern"] == "^[D][0-9]+$"


def test_현황_보고는_완료_칸의_출발입니다() -> None:
    drafts = ProjectRelationOutput.model_validate(_output(completes=[_link("S1")])).to_drafts()
    assert [draft.source for draft in drafts.relations] == ["S1"]
