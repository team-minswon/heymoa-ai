from dataclasses import dataclass
from enum import StrEnum

__all__ = ["ProjectLinkKind"]


@dataclass(frozen=True, slots=True)
class ProjectLinkDefinition:
    label: str
    version: int = 1


class ProjectLinkKind(StrEnum):
    """프로젝트 사이의 연결입니다. 같은 프로젝트 안의 항목 관계(`ProjectRelationKind`)와 다릅니다.

    방향은 source 프로젝트에서 target 프로젝트로 읽습니다. 후속은 "source 가 target 의 결과를
    이어 다음 일을 정했다", 의존은 "source 의 결정이 target 의 완료를 전제한다" 입니다.
    """

    FOLLOWS = "FOLLOWS"
    DEPENDS_ON = "DEPENDS_ON"
    RELATES_TO = "RELATES_TO"

    @property
    def definition(self) -> ProjectLinkDefinition:
        return _DEFINITIONS[self]


_DEFINITIONS = {
    ProjectLinkKind.FOLLOWS: ProjectLinkDefinition("후속"),
    ProjectLinkKind.DEPENDS_ON: ProjectLinkDefinition("의존"),
    ProjectLinkKind.RELATES_TO: ProjectLinkDefinition("관련"),
}
