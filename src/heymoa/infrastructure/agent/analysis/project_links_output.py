"""프로젝트 간 연결 제안의 모델 출력입니다. 번호는 이번 입력의 프로젝트·항목 번호표로 되돌립니다.

다음 프로젝트 제안의 식별자는 모델이 아니라 코드가 순서로 매깁니다(`next-1`). 모델이 id 를
지어내는 자리를 아예 두지 않습니다.
"""

from pydantic import BaseModel, ConfigDict, Field, StrictInt

from heymoa.application.dto.project_analysis.input import ProjectInput
from heymoa.application.dto.project_analysis.links import (
    CrossProjectLinks,
    NextProjectProposal,
    ProjectBasis,
    ProjectLink,
)
from heymoa.application.services.project_references import resolve_approved
from heymoa.domain.value_objects.meeting_relation import RelationJudgment
from heymoa.domain.value_objects.project_link import ProjectLinkKind

__all__ = ["LinksOutput"]

_KINDS = "\n".join(f"{kind.value}({kind.definition.label})" for kind in ProjectLinkKind)


class LinksValue(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ItemNumberOutput(LinksValue):
    number: StrictInt
    revision: StrictInt


class BasisOutput(LinksValue):
    project: StrictInt = Field(description="projects 의 번호입니다.")
    items: list[ItemNumberOutput] = Field(
        description="그 프로젝트 items 의 번호·revision 입니다. 하나 이상입니다."
    )

    def to_basis(self, inputs: ProjectInput) -> ProjectBasis:
        project_id = inputs.project_numbers().require_item(self.project, "프로젝트")
        snapshot = inputs.snapshot_of(project_id)
        return ProjectBasis(
            project_id,
            tuple(resolve_approved(snapshot, item.number, item.revision) for item in self.items),
        )


class LinkOutput(LinksValue):
    """연결 하나입니다. enum 필드의 설명은 object 의 description 에 둡니다 — `$ref` 옆 키워드는
    게이트웨이의 strict JSON schema 가 거절합니다(APP-579)."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "description": "연결 하나입니다. kind:\n"
            + _KINDS
            + "\njudgment: 양쪽 근거로 확인되면 PROPOSED, 해석이 갈리면 UNCERTAIN 입니다."
        },
    )
    source: BasisOutput
    target: BasisOutput
    kind: ProjectLinkKind
    judgment: RelationJudgment
    reason: str
    conditions: str | None = Field(description="UNCERTAIN 이면 무엇이 확인돼야 성립하는지입니다.")

    def to_link(self, inputs: ProjectInput) -> ProjectLink:
        return ProjectLink(
            self.source.to_basis(inputs),
            self.target.to_basis(inputs),
            self.kind,
            self.judgment,
            self.reason,
            self.conditions,
        )


class ProposalOutput(LinksValue):
    title: str
    purpose: str
    scope: str
    reason: str
    basis: list[BasisOutput] = Field(description="이 제안이 드러난 프로젝트별 근거 항목입니다.")


class LinksOutput(LinksValue):
    links: list[LinkOutput]
    proposals: list[ProposalOutput] = Field(
        description="입력의 어느 프로젝트에도 속하지 않는 다음 프로젝트 후보입니다."
    )
    limitations: list[str]

    def to_result(self, inputs: ProjectInput) -> CrossProjectLinks:
        return CrossProjectLinks(
            tuple(link.to_link(inputs) for link in self.links),
            tuple(
                NextProjectProposal(
                    f"next-{number}",
                    proposal.title,
                    proposal.purpose,
                    proposal.scope,
                    proposal.reason,
                    tuple(basis.to_basis(inputs) for basis in proposal.basis),
                )
                for number, proposal in enumerate(self.proposals, 1)
            ),
            tuple(self.limitations),
        )
