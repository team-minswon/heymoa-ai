"""회의 관계 생성(RELATIONS 영역)이 실제 게이트웨이 모델을 지나는지 보는 smoke 입니다.

입력은 실시간 lane 이 실제로 만든 명제를 굳힌 fixture(`tests/fixtures/meeting_analysis/smoke/`)이고
회의 하나에 모델 호출 하나라 몇 초면 끝납니다. 여섯 회의를 실시간 lane 부터 다시 흘리는 실측은
분 단위라 마지막 확인으로만 씁니다. 이 경로는 병합 뒤 한 번도 실제 모델을 지난 적이 없어
출력 스키마가 400 으로 거절되는 것을 아무도 몰랐습니다(APP-579).

판정은 하한선입니다 — 스키마가 받아들여지고, 선별 뒤 관계가 하나 이상 남고, 안건이 있으면
안건 소속이 붙고, 버린 관계가 낸 관계의 절반을 넘지 않습니다.
"""

from pathlib import Path

import pytest

from benchmarks.meeting.cases import read_meeting_input
from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.result import AnalysisRegion, RelationDrafts
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.meeting_references import RelationScreening, screen_relations
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from tests.evaluation.execution import Once

CASE_DIR = Path(__file__).resolve().parents[2] / "fixtures/meeting_analysis/smoke"
CASES = tuple(sorted(CASE_DIR.glob("*.json")))
IDS = tuple(path.stem for path in CASES)

pytestmark = pytest.mark.parametrize("path", CASES, ids=IDS)


@pytest.fixture(scope="session")
def screen_once() -> Once[str, RelationScreening]:
    return Once()


async def _screened(
    path: Path, generator: LangChainMeetingGenerator, once: Once[str, RelationScreening]
) -> tuple[MeetingInput, RelationScreening]:
    inputs = read_meeting_input(path)

    async def run() -> RelationScreening:
        drafts = await generator.generate_region(inputs, AnalysisRegion.RELATIONS, Tsid(9))
        assert isinstance(drafts, RelationDrafts)
        return screen_relations(inputs, drafts)

    return inputs, await once.run(path.stem, run)


async def test_스키마가_받아들여지고_선별_뒤_관계가_남습니다(
    path: Path,
    meeting_generator: LangChainMeetingGenerator,
    screen_once: Once[str, RelationScreening],
) -> None:
    _, screening = await _screened(path, meeting_generator, screen_once)
    assert len(screening.result.relations) >= 1, screening.dropped


async def test_안건이_있으면_안건_소속이_붙습니다(
    path: Path,
    meeting_generator: LangChainMeetingGenerator,
    screen_once: Once[str, RelationScreening],
) -> None:
    inputs, screening = await _screened(path, meeting_generator, screen_once)
    if not any(p.kind is ProposalKind.AGENDA for p in inputs.proposals):
        pytest.skip("안건 명제가 없는 회의입니다")
    assert any(r.kind is MeetingRelationKind.BELONGS_TO for r in screening.result.relations)


async def test_버린_관계가_낸_관계의_절반을_넘지_않습니다(
    path: Path,
    meeting_generator: LangChainMeetingGenerator,
    screen_once: Once[str, RelationScreening],
) -> None:
    _, screening = await _screened(path, meeting_generator, screen_once)
    emitted = len(screening.result.relations) + len(screening.dropped)
    assert len(screening.dropped) * 2 <= emitted, [d.reason for d in screening.dropped]
