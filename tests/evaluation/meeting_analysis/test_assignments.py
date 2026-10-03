"""할 일마다 담당·기한을 붙이는 호출(RELATIONS 영역의 둘째 호출)의 골든 셋입니다.

입력은 관계 smoke 와 같은 합성 회의 다섯과 담당이 불분명한 합성 회의 하나이고, 기대값은
`cases/assignments.json` 에 있습니다. 분석 기준 날짜를 고정해 상대 기한을 날짜로 채점합니다.

spec 「평가」의 넷을 잽니다.

- 틀린 확정 담당 비율 — 확정한 담당 중 사람이 틀렸거나 미정이어야 하는데 확정한 비율
- 미정 유지 — 근거가 약해 미정이어야 하는 할 일이 미정으로 남은 비율
- 기한 일치 — 기한을 채점하는 할 일의 확정 기한이 기대(날짜 또는 미정)와 같은 비율
- 재실행 일치 — 같은 입력을 두 번 돌려 담당·기한이 같은 할 일의 비율

회의 하나에 호출 둘(재실행 포함)입니다. 할 일별 결과와 버린 사유는
`.cache/eval/meeting_assignments.json` 에 남깁니다. 문턱은 첫 측정 값에서 정했습니다.
"""

import json
from dataclasses import asdict, dataclass, replace
from datetime import date
from pathlib import Path
from typing import Any

import pytest

from benchmarks.meeting.cases import read_meeting_input
from heymoa.application.dto.assignee import MeetingAssignee, SpeakerAssigneeDto
from heymoa.application.dto.meeting_analysis.input import (
    MeetingInputDto,
    MeetingParticipantDto,
    ParticipantKind,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.services.meeting_analysis.relations.assignments import (
    AssignmentScreening,
    screen_assignments,
    select_assignment_windows,
)
from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from heymoa.infrastructure.policies.loading import load_policies
from tests.evaluation.execution import Once

TESTS_ROOT = Path(__file__).resolve().parents[2]
CASES: dict[str, Any] = json.loads(
    (Path(__file__).parent / "cases" / "assignments.json").read_text(encoding="utf-8")
)
ANALYSIS_DATE = date.fromisoformat(CASES["analysisDate"])
RECORD_PATH = TESTS_ROOT.parent / ".cache/eval/meeting_assignments.json"
RUNS = 2

WRONG_ASSIGNEE_CEILING = 0.0
"""첫 측정(2026-09-12, 발화 창 3) 값입니다. 확정 담당 19건 중 틀린 것 0건."""
UNDETERMINED_FLOOR = 1.0
"""첫 측정 값입니다. 미정이어야 하는 할 일 2건 중 2건이 미정."""
DUE_MATCH_FLOOR = 1.0
"""첫 측정 값입니다. 기한을 채점하는 할 일 18건 중 18건이 일치."""
RERUN_AGREEMENT_FLOOR = 1.0
"""첫 측정 값입니다. 할 일 21건 중 21건이 두 번 돌려 같음."""

type _Person = dict[str, str] | None
"""`{"speaker": 이름}` · `{"participant": 이름}` · 미정(None) 입니다. 기대값과 같은 모양입니다."""


@dataclass(frozen=True, slots=True)
class _Item:
    meeting: str
    proposal: str
    expected: dict[str, Any]
    assignees: tuple[_Person, ...]
    """실행마다의 확정 담당입니다."""
    dues: tuple[str | None, ...]
    """실행마다의 확정 기한입니다."""

    def is_wrong_assignee(self) -> bool:
        """확정한 담당이 기대한 사람이 아닙니다. 사람이 같고 참조 모양만 다르면 틀리지 않은 것으로 칩니다."""
        actual = self.assignees[0]
        return actual is not None and _name(actual) != _name(self.expected["assignee"])

    def is_due_scored(self) -> bool:
        return "due" in self.expected

    def is_consistent(self) -> bool:
        return len(set(self.assignees_json())) == 1 and len(set(self.dues)) == 1

    def assignees_json(self) -> tuple[str, ...]:
        return tuple(
            json.dumps(person, ensure_ascii=False, sort_keys=True) for person in self.assignees
        )


@dataclass(frozen=True, slots=True)
class _Measurement:
    items: tuple[_Item, ...]
    dropped: tuple[str, ...]

    def wrong_assignee_rate(self) -> float:
        """확정한 담당이 하나도 없으면 틀린 확정도 없어 0 입니다. 미정만 낸 실행은 미정 유지 쪽이 잡습니다."""
        confirmed = [item for item in self.items if item.assignees[0] is not None]
        if not confirmed:
            return 0.0
        return sum(item.is_wrong_assignee() for item in confirmed) / len(confirmed)

    def undetermined_rate(self) -> float:
        weak = [item for item in self.items if item.expected["assignee"] is None]
        return sum(item.assignees[0] is None for item in weak) / len(weak)

    def due_match_rate(self) -> float:
        scored = [item for item in self.items if item.is_due_scored()]
        return sum(1 for item in scored if item.dues[0] == item.expected["due"]) / len(scored)

    def rerun_agreement_rate(self) -> float:
        return sum(item.is_consistent() for item in self.items) / len(self.items)


def _name(person: _Person) -> str | None:
    return None if person is None else next(iter(person.values()))


def _meeting(case: dict[str, Any]) -> MeetingInputDto:
    return replace(
        read_meeting_input(TESTS_ROOT / case["input"]),
        analysis_date=ANALYSIS_DATE,
        participants=tuple(
            MeetingParticipantDto(ParticipantKind(item["type"]), Tsid(item["id"]), item["name"])
            for item in case["participants"]
        ),
    )


def _person(inputs: MeetingInputDto, assignee: MeetingAssignee | None) -> _Person:
    if assignee is None:
        return None
    if isinstance(assignee, SpeakerAssigneeDto):
        return {"speaker": assignee.speaker_id}
    names = {(item.kind, item.id): item.name for item in inputs.participants}
    return {"participant": names[(assignee.kind, assignee.id)]}


async def _screen(
    inputs: MeetingInputDto, generator: LangChainMeetingGenerator
) -> AssignmentScreening:
    windows = select_assignment_windows(inputs, load_policies().meeting_analysis.assignment_window)
    return screen_assignments(inputs, await generator.generate_assignments(windows, Tsid(9)))


async def _judge(generator: LangChainMeetingGenerator) -> _Measurement:
    items: list[_Item] = []
    dropped: list[str] = []
    for case in CASES["meetings"]:
        inputs = _meeting(case)
        runs = [await _screen(inputs, generator) for _ in range(RUNS)]
        dropped.extend(f"{Path(case['input']).stem}: {item.reason}" for item in runs[0].dropped)
        found = [{item.proposal.id: item for item in run.assignments} for run in runs]
        for expected in case["expect"]:
            proposal = parse_tsid(expected["proposal"])
            results = [run[proposal] for run in found]
            items.append(
                _Item(
                    Path(case["input"]).stem,
                    expected["proposal"],
                    expected,
                    tuple(_person(inputs, result.assignee) for result in results),
                    tuple(
                        None if result.due is None else result.due.isoformat() for result in results
                    ),
                )
            )
    measurement = _Measurement(tuple(items), tuple(dropped))
    _record(measurement)
    return measurement


def _record(measurement: _Measurement) -> None:
    RECORD_PATH.parent.mkdir(parents=True, exist_ok=True)
    summary = {
        "wrong_assignee_rate": measurement.wrong_assignee_rate(),
        "undetermined_rate": measurement.undetermined_rate(),
        "due_match_rate": measurement.due_match_rate(),
        "rerun_agreement_rate": measurement.rerun_agreement_rate(),
    }
    RECORD_PATH.write_text(
        json.dumps(
            {
                "summary": summary,
                "items": [asdict(item) for item in measurement.items],
                "dropped": measurement.dropped,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )


async def _measured(
    generator: LangChainMeetingGenerator, once: Once[str, _Measurement]
) -> _Measurement:
    return await once.run("assignments", lambda: _judge(generator))


def _describe(items: list[_Item]) -> str:
    return "\n".join(
        f"  {item.meeting} {item.proposal}: 기대 {item.expected} / 담당 {item.assignees} 기한 {item.dues}"
        for item in items
    )


@pytest.fixture(scope="session")
def assignment_once() -> Once[str, _Measurement]:
    return Once()


async def test_틀린_확정_담당_비율이_기준선을_넘지_않습니다(
    meeting_generator: LangChainMeetingGenerator, assignment_once: Once[str, _Measurement]
) -> None:
    measurement = await _measured(meeting_generator, assignment_once)
    wrong = [item for item in measurement.items if item.is_wrong_assignee()]
    assert measurement.wrong_assignee_rate() <= WRONG_ASSIGNEE_CEILING, _describe(wrong)


async def test_근거가_약한_할_일은_담당을_미정으로_남깁니다(
    meeting_generator: LangChainMeetingGenerator, assignment_once: Once[str, _Measurement]
) -> None:
    measurement = await _measured(meeting_generator, assignment_once)
    confirmed = [
        item
        for item in measurement.items
        if item.expected["assignee"] is None and item.assignees[0] is not None
    ]
    assert measurement.undetermined_rate() >= UNDETERMINED_FLOOR, _describe(confirmed)


async def test_기한이_기대한_날짜나_미정과_같습니다(
    meeting_generator: LangChainMeetingGenerator, assignment_once: Once[str, _Measurement]
) -> None:
    measurement = await _measured(meeting_generator, assignment_once)
    missed = [
        item
        for item in measurement.items
        if item.is_due_scored() and item.dues[0] != item.expected["due"]
    ]
    assert measurement.due_match_rate() >= DUE_MATCH_FLOOR, _describe(missed)


async def test_같은_입력을_다시_돌려도_담당과_기한이_같습니다(
    meeting_generator: LangChainMeetingGenerator, assignment_once: Once[str, _Measurement]
) -> None:
    measurement = await _measured(meeting_generator, assignment_once)
    changed = [item for item in measurement.items if not item.is_consistent()]
    assert measurement.rerun_agreement_rate() >= RERUN_AGREEMENT_FLOOR, _describe(changed)
