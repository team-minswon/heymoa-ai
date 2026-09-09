"""프로젝트 간 연결과 다음 프로젝트 제안입니다. 승인 사실이 아니라 사람이 검토할 제안입니다.

연결은 실제 프로젝트와 양쪽의 승인 근거를 가리키고, 다음 프로젝트 제안은 아직 없는 프로젝트라
미승인 제안 식별자(`next-1`)만 갖습니다. 없는 프로젝트 id 를 만들어 사실처럼 돌려주지 않습니다.
"""

from dataclasses import dataclass, field

from heymoa.application.dto.project_analysis.input import ApprovedReference
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.domain.value_objects.project_link import ProjectLinkKind

__all__ = ["CrossProjectLinks", "NextProjectProposal", "ProjectBasis", "ProjectLink"]


@dataclass(frozen=True, slots=True)
class ProjectBasis:
    """한 프로젝트 쪽의 근거입니다. 항목 revision 은 모델이 읽은 승인본의 값이어야 합니다."""

    project_id: Tsid
    items: tuple[ApprovedReference, ...]

    def __post_init__(self) -> None:
        if not self.items or len(self.items) != len(set(self.items)):
            raise ValueError("프로젝트 근거에는 중복 없는 실제 승인항목이 필요합니다")


@dataclass(frozen=True, slots=True)
class ProjectLink:
    source: ProjectBasis
    target: ProjectBasis
    kind: ProjectLinkKind
    judgment: RelationJudgment
    reason: str
    conditions: str | None = None
    label: str = field(init=False)
    definition_version: int = field(init=False)

    def __post_init__(self) -> None:
        definition = self.kind.definition
        object.__setattr__(self, "label", definition.label)
        object.__setattr__(self, "definition_version", definition.version)
        if self.source.project_id == self.target.project_id:
            raise ValueError("프로젝트 간 연결의 양쪽은 다른 프로젝트여야 합니다")
        if not self.reason.strip():
            raise ValueError("프로젝트 간 연결의 이유가 필요합니다")
        if self.conditions is not None and not self.conditions.strip():
            raise ValueError("적용 조건은 빈 문자열 대신 미지정을 구분해야 합니다")


@dataclass(frozen=True, slots=True)
class NextProjectProposal:
    proposal_id: str
    title: str
    purpose: str
    scope: str
    reason: str
    basis: tuple[ProjectBasis, ...]

    def __post_init__(self) -> None:
        if any(
            not value.strip()
            for value in (self.proposal_id, self.title, self.purpose, self.scope, self.reason)
        ):
            raise ValueError("다음 프로젝트 제안에는 식별자·제목·목적·범위·이유가 필요합니다")
        projects = [basis.project_id for basis in self.basis]
        if not projects or len(projects) != len(set(projects)):
            raise ValueError("다음 프로젝트 제안에는 프로젝트마다 하나씩의 근거가 필요합니다")


@dataclass(frozen=True, slots=True)
class CrossProjectLinks:
    links: tuple[ProjectLink, ...]
    proposals: tuple[NextProjectProposal, ...]
    limitations: tuple[str, ...] = ()

    def __post_init__(self) -> None:
        keys = [(link.source.project_id, link.target.project_id, link.kind) for link in self.links]
        if len(keys) != len(set(keys)):
            raise ValueError("같은 두 프로젝트의 같은 종류 연결을 여러 번 제안할 수 없습니다")
        ids = [proposal.proposal_id for proposal in self.proposals]
        if len(ids) != len(set(ids)):
            raise ValueError("다음 프로젝트 제안 식별자가 중복되었습니다")
        if any(not value.strip() for value in self.limitations):
            raise ValueError("판정 한계는 빈 설명일 수 없습니다")
