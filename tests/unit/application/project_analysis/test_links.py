"""프로젝트 간 연결 제안의 값과 검증입니다. 없는 프로젝트·옛 revision 은 결과째 거절합니다."""

from dataclasses import replace

import pytest

from heymoa.application.dto.project_analysis.input import (
    ApprovedReference,
    ProjectInput,
    ProjectSnapshot,
)
from heymoa.application.dto.project_analysis.job import ProjectAnalysisRequest, ProjectPurpose
from heymoa.application.dto.project_analysis.links import (
    CrossProjectLinks,
    NextProjectProposal,
    ProjectBasis,
    ProjectLink,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.project_references import validate_cross_project_links
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.domain.value_objects.project_link import ProjectLinkKind
from tests.unit.application.project_analysis import test_values as values

snapshot = values.snapshot
OTHER = Tsid(77)


@pytest.fixture
def inputs(snapshot: ProjectSnapshot) -> ProjectInput:
    return ProjectInput(snapshot, None, (replace(snapshot, project_id=OTHER),))


def basis(project_id: Tsid, snapshot: ProjectSnapshot, index: int = 0) -> ProjectBasis:
    return ProjectBasis(project_id, (snapshot.items[index].reference,))


def link(inputs: ProjectInput, kind: ProjectLinkKind = ProjectLinkKind.FOLLOWS) -> ProjectLink:
    return ProjectLink(
        basis(inputs.project.project_id, inputs.project),
        basis(OTHER, inputs.related[0], 1),
        kind,
        RelationJudgment.PROPOSED,
        "결제 결정이 정산 작업을 전제합니다",
    )


def test_연결은_종류의_표시_이름과_정의_버전을_갖습니다(inputs: ProjectInput) -> None:
    found = link(inputs, ProjectLinkKind.DEPENDS_ON)

    assert (found.label, found.definition_version) == ("의존", 1)


def test_같은_프로젝트_사이의_연결은_만들지_않습니다(inputs: ProjectInput) -> None:
    same = basis(inputs.project.project_id, inputs.project)
    with pytest.raises(ValueError, match="다른 프로젝트"):
        ProjectLink(same, same, ProjectLinkKind.RELATES_TO, RelationJudgment.PROPOSED, "이유")


def test_근거_없는_프로젝트_쪽은_만들지_않습니다() -> None:
    with pytest.raises(ValueError, match="승인항목"):
        ProjectBasis(OTHER, ())


def test_입력의_프로젝트가_중복되면_거절합니다(snapshot: ProjectSnapshot) -> None:
    with pytest.raises(ValueError, match="중복"):
        ProjectInput(snapshot, None, (snapshot,))


def test_회의_비교와_프로젝트_간_연결은_한_요청에_같이_오지_않습니다(inputs: ProjectInput) -> None:
    with pytest.raises(ValueError, match="관련 프로젝트"):
        ProjectAnalysisRequest(
            Tsid(1), ProjectPurpose.CONCEPT_SUMMARY, inputs, CallbackTarget("http://s/c", None)
        )


def test_검증은_현재_승인본에_있는_근거만_통과시킵니다(inputs: ProjectInput) -> None:
    result = CrossProjectLinks((link(inputs),), ())

    assert validate_cross_project_links(inputs, result) is result


@pytest.mark.parametrize("fault", ["project", "revision"])
def test_없는_프로젝트나_옛_revision_근거는_결과째_거절합니다(
    inputs: ProjectInput, fault: str
) -> None:
    found = link(inputs)
    stale = (
        replace(found, target=ProjectBasis(Tsid(99), found.target.items))
        if fault == "project"
        else replace(found, target=ProjectBasis(OTHER, (ApprovedReference(Tsid(5), 9),)))
    )
    with pytest.raises(ValueError):
        validate_cross_project_links(inputs, CrossProjectLinks((stale,), ()))


def test_다음_프로젝트_제안은_프로젝트마다_근거_하나씩이고_식별자가_유일합니다(
    inputs: ProjectInput,
) -> None:
    proposal = NextProjectProposal(
        "next-1",
        "정산 자동화",
        "결제와 정산의 대사를 자동화한다",
        "두 프로젝트의 결정이 닿는 범위",
        "양쪽 결정이 같은 대사를 전제합니다",
        (basis(inputs.project.project_id, inputs.project), basis(OTHER, inputs.related[0])),
    )
    with pytest.raises(ValueError, match="식별자"):
        CrossProjectLinks((), (proposal, proposal))
    assert validate_cross_project_links(inputs, CrossProjectLinks((), (proposal,))).proposals == (
        proposal,
    )
