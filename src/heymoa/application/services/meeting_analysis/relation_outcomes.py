"""프로젝트 관계와 회의 연결, 두 판정 결과를 관계 영역 하나로 합치는 규칙입니다."""

from collections.abc import Callable

from heymoa.application.dto.meeting_analysis.meeting_links import MeetingLinkDto
from heymoa.application.dto.meeting_analysis.relation_pairs import RelationCallResultDto
from heymoa.application.dto.meeting_analysis.result import (
    RELATIONS_FAILED,
    RegionFailureDto,
    RegionSuccessDto,
    RelationResultDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.domain.value_objects.meeting_link import LinkFate

__all__ = ["merge_relation_outcomes", "relation_result"]

_FAILED_CALL = RelationCallResultDto(failed=1)


def merge_relation_outcomes(
    project: RegionSuccessDto[RelationCallResultDto] | RegionFailureDto,
    meeting: RelationCallResultDto | RegionFailureDto,
    new_version: Callable[[], Tsid],
) -> RegionSuccessDto[RelationResultDto] | RegionFailureDto:
    """둘을 합칩니다. 순서대로 봅니다.

    1. 어느 쪽이든 제공사 차단이면 그것이 결과입니다.
    2. 실패한 쪽은 실패 호출 하나로 셉니다.
    3. 실패가 있는데 끝까지 판정한 호출이 하나도 없으면 영역 실패입니다. 앞선 실패를 그대로 냅니다.
    4. 그 밖에는 강한 관계와 이어짐을 각자의 칸에 둡니다. 판은 프로젝트 쪽 것을 쓰고, 없을 때만 새로 뽑습니다.
    """
    for side in (project, meeting):
        if isinstance(side, RegionFailureDto) and side.is_blocked:
            return side
    calls = (project.result if isinstance(project, RegionSuccessDto) else _FAILED_CALL) + (
        _FAILED_CALL if isinstance(meeting, RegionFailureDto) else meeting
    )
    if calls.failed and not calls.checked:
        for side in (project, meeting):
            if isinstance(side, RegionFailureDto):
                return side
        return RELATIONS_FAILED
    version = project.version if isinstance(project, RegionSuccessDto) else new_version()
    return RegionSuccessDto(version, relation_result(calls.links))


def relation_result(links: tuple[MeetingLinkDto, ...]) -> RelationResultDto:
    """강한 관계는 충돌 칸에, 이어짐은 회의 연결 칸에 둡니다."""
    return RelationResultDto(
        conflicts=tuple(link for link in links if link.fate.is_strong()),
        meeting_links=tuple(link for link in links if link.fate is LinkFate.SUCCEEDS),
    )
