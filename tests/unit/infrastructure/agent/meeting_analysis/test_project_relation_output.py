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


def test_그_종류가_받지_않는_출발_명제는_그_관계만_버립니다() -> None:
    """대체는 결정에서만 나갑니다. 이슈 I1 에서 나가는 대체는 스키마가 받지 않습니다."""
    drafts = ProjectRelationOutput.model_validate(
        _output(replaces=[_link("I1"), _link("D1")])
    ).to_drafts()
    assert ([draft.source for draft in drafts.relations], drafts.rejected) == (["D1"], 1)


def test_견주지_않는_종류의_명제는_어느_칸에서도_출발이_아닙니다() -> None:
    """현황 보고 S1 은 완료 관계의 출발 종류이지만 프로젝트와 견주지 않습니다."""
    drafts = ProjectRelationOutput.model_validate(
        _output(completes=[_link("S1"), _link("T1")])
    ).to_drafts()
    assert ([draft.source for draft in drafts.relations], drafts.rejected) == (["T1"], 1)
