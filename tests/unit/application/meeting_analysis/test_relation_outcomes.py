"""프로젝트 관계와 회의 연결을 관계 영역 하나로 합치는 규칙입니다."""

from heymoa.application.dto.meeting_analysis.relation_pairs import RelationCallResultDto
from heymoa.application.dto.meeting_analysis.result import (
    MODEL_BLOCKED,
    RELATIONS_FAILED,
    RegionFailureDto,
    RegionSuccessDto,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_analysis.relation_outcomes import (
    merge_relation_outcomes,
)

PROJECT_VERSION = Tsid(1)
NEW_VERSION = Tsid(2)
CHECKED = RelationCallResultDto(completed=1, checked=1)
TIMEOUT = RegionFailureDto("GENERATION_TIMEOUT", "기한을 넘겼습니다.")


def _merge(
    project: RegionSuccessDto[RelationCallResultDto] | RegionFailureDto,
    meeting: RelationCallResultDto | RegionFailureDto,
) -> object:
    return merge_relation_outcomes(project, meeting, lambda: NEW_VERSION)


def test_차단은_다른_쪽이_성공해도_결과입니다() -> None:
    assert _merge(RegionSuccessDto(PROJECT_VERSION, CHECKED), MODEL_BLOCKED) is MODEL_BLOCKED


def test_판정한_호출이_없으면_앞선_실패를_그대로_냅니다() -> None:
    assert _merge(TIMEOUT, RelationCallResultDto()) is TIMEOUT


def test_실패만_있고_넘길_실패가_없으면_관계_실패입니다() -> None:
    project = RegionSuccessDto(PROJECT_VERSION, RelationCallResultDto(completed=1, failed=1))

    assert _merge(project, RelationCallResultDto()) is RELATIONS_FAILED


def test_한쪽만_실패해도_다른_쪽이_판정했으면_성공이고_새_판을_뽑습니다() -> None:
    merged = _merge(TIMEOUT, CHECKED)

    assert isinstance(merged, RegionSuccessDto) and merged.version == NEW_VERSION


def test_프로젝트_쪽이_성공했으면_그_판을_씁니다() -> None:
    merged = _merge(RegionSuccessDto(PROJECT_VERSION, CHECKED), RelationCallResultDto())

    assert isinstance(merged, RegionSuccessDto) and merged.version == PROJECT_VERSION
