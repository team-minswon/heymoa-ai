"""이번 회의 명제를 프로젝트의 현재 결정·할 일과 견주는 호출(RELATIONS 영역의 셋째 호출)의 골든 셋입니다.

입력은 관계 smoke 와 같은 합성 회의 다섯과, 그 회의가 뒤집거나 잇는 옛 결정·할 일과 무관한 항목으로
합성한 프로젝트이고, 기대값은 `cases/project_relations.json` 에 있습니다. 후보 검색은 건너뛰고 프로젝트
항목 전부를 모든 명제의 후보로 보여 판정만 잽니다. 후보 검색은 `test_project_candidates.py` 가 잽니다.

충돌·대체 부류(REPLACES·CONFLICTS_WITH)의 정밀도·재현율을 잽니다. 판정이 갈릴 수 있는 쌍
(`required: false`)은 재현율에서 빼고, 거기서 받아들이는 종류로 낸 관계는 오답으로 치지 않습니다.
회의 하나에 호출 하나이고, 관계·할 일 변경·버린 사유는 `.cache/eval/meeting_project_relations.json` 에
남깁니다. 문턱은 첫 측정 값에서 정했습니다.
"""

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest

from benchmarks.meeting.cases import read_meeting_input
from heymoa.application.dto.meeting_analysis.project_relation import (
    ProjectRelationInputDto,
    ProjectRelationSourceDto,
)
from heymoa.application.dto.project_analysis.input import ApprovedItemDto, ApprovedReferenceDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.services.meeting_analysis.relations.project_relations import (
    ProjectRelationScreening,
    screen_project_relations,
)
from heymoa.domain.value_objects.project_relation import ProjectRelationKind
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.domain.value_objects.task import TaskStatus
from heymoa.infrastructure.agent.analysis.meeting import LangChainMeetingGenerator
from tests.evaluation.execution import Once

TESTS_ROOT = Path(__file__).resolve().parents[2]
CASES: dict[str, Any] = json.loads(
    (Path(__file__).parent / "cases" / "project_relations.json").read_text(encoding="utf-8")
)
RECORD_PATH = TESTS_ROOT.parent / ".cache/eval/meeting_project_relations.json"
CONFLICT_KINDS = frozenset({ProjectRelationKind.REPLACES, ProjectRelationKind.CONFLICTS_WITH})

PRECISION_FLOOR = 1.0
"""첫 측정(2026-09-12) 값입니다. 충돌·대체로 낸 관계 13건이 모두 받아들이는 쌍."""
RECALL_FLOOR = 1.0
"""첫 측정 값입니다. 반드시 잡아야 할 충돌·대체 쌍 9건을 모두 잡음."""


@dataclass(frozen=True, slots=True)
class _Expected:
    project: str
    source: Tsid
    target: Tsid
    kinds: frozenset[ProjectRelationKind]
    required: bool

    def is_conflict(self) -> bool:
        return bool(self.kinds & CONFLICT_KINDS)


@dataclass(frozen=True, slots=True)
class _Predicted:
    project: str
    source: Tsid
    target: Tsid
    kind: ProjectRelationKind


@dataclass(frozen=True, slots=True)
class _Measurement:
    expected: tuple[_Expected, ...]
    predicted: tuple[_Predicted, ...]

    def wrong_conflicts(self) -> tuple[_Predicted, ...]:
        """충돌·대체로 냈는데 그 쌍의 기대 종류에 없는 관계입니다."""
        return tuple(
            item
            for item in self.predicted
            if item.kind in CONFLICT_KINDS
            and not any(self._accepts(each, item) for each in self.expected)
        )

    def missed_conflicts(self) -> tuple[_Expected, ...]:
        """충돌·대체여야 하는데 받아들이는 충돌·대체 종류로 나오지 않은 쌍입니다."""
        return tuple(
            each
            for each in self.expected
            if each.required
            and each.is_conflict()
            and not any(
                item.kind in CONFLICT_KINDS and self._accepts(each, item) for item in self.predicted
            )
        )

    def precision(self) -> float:
        conflicts = [item for item in self.predicted if item.kind in CONFLICT_KINDS]
        if not conflicts:
            return 1.0
        return 1 - len(self.wrong_conflicts()) / len(conflicts)

    def recall(self) -> float:
        required = [each for each in self.expected if each.required and each.is_conflict()]
        return 1 - len(self.missed_conflicts()) / len(required)

    @staticmethod
    def _accepts(expected: _Expected, predicted: _Predicted) -> bool:
        return (expected.project, expected.source, expected.target) == (
            predicted.project,
            predicted.source,
            predicted.target,
        ) and predicted.kind in expected.kinds


def approved_item(target: dict[str, Any]) -> ApprovedItemDto:
    """골든 셋의 프로젝트 항목 하나를 현재 승인 항목으로 만듭니다. 할 일은 열린 상태입니다."""
    kind = ProposalKind(target["kind"])
    return ApprovedItemDto(
        ApprovedReferenceDto(Tsid(target["id"]), 1),
        kind,
        target["content"],
        True,
        TaskStatus.OPEN if kind is ProposalKind.ACTION_ITEM else None,
        None,
        None,
        (),
    )


def _project_input(case: dict[str, Any]) -> ProjectRelationInputDto:
    meeting = read_meeting_input(TESTS_ROOT / case["input"])
    targets = tuple(approved_item(target) for target in case["targets"])
    references = tuple(item.reference for item in targets)
    sources = tuple(
        ProjectRelationSourceDto(item.reference, references) for item in meeting.current_items
    )
    return ProjectRelationInputDto(meeting, sources, targets, ())


async def _judge(generator: LangChainMeetingGenerator) -> _Measurement:
    expected: list[_Expected] = []
    predicted: list[_Predicted] = []
    records: list[dict[str, Any]] = []
    for case in CASES["projects"]:
        project = Path(case["input"]).stem
        inputs = _project_input(case)
        screening = screen_project_relations(
            inputs, await generator.generate_project_relations(inputs, Tsid(9))
        )
        expected.extend(
            _Expected(
                project,
                parse_tsid(each["source"]),
                Tsid(each["target"]),
                frozenset(ProjectRelationKind(kind) for kind in each["kinds"]),
                each["required"],
            )
            for each in case["expect"]
        )
        predicted.extend(
            _Predicted(project, item.source.id, item.target.id, item.kind)
            for item in screening.relations
        )
        records.append(_record_project(project, case, screening))
    measurement = _Measurement(tuple(expected), tuple(predicted))
    RECORD_PATH.parent.mkdir(parents=True, exist_ok=True)
    RECORD_PATH.write_text(
        json.dumps(
            {
                "summary": {"precision": measurement.precision(), "recall": measurement.recall()},
                "projects": records,
            },
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return measurement


def _record_project(
    project: str, case: dict[str, Any], screening: ProjectRelationScreening
) -> dict[str, Any]:
    contents = {Tsid(target["id"]): target["content"] for target in case["targets"]}
    return {
        "project": project,
        "relations": [
            {
                "source": item.source.id.to_string(),
                "target": contents[item.target.id],
                "kind": item.kind,
                "judgment": item.judgment,
                "endsTarget": item.ends_target,
                "reason": item.reason,
            }
            for item in screening.relations
        ],
        "taskChanges": [
            {
                "source": item.proposal.id.to_string(),
                "target": contents[item.target.id],
                "status": item.status,
                "assignee": None if item.assignee is None else repr(item.assignee.value),
                "due": None
                if item.due is None or item.due.value is None
                else item.due.value.isoformat(),
                "reason": item.reason,
            }
            for item in screening.task_changes
        ],
        "dropped": [item.reason for item in screening.dropped],
    }


async def _measured(
    generator: LangChainMeetingGenerator, once: Once[str, _Measurement]
) -> _Measurement:
    return await once.run("project_relations", lambda: _judge(generator))


@pytest.fixture(scope="session")
def project_relation_once() -> Once[str, _Measurement]:
    return Once()


async def test_충돌과_대체_관계의_정밀도가_기준선_이상입니다(
    meeting_generator: LangChainMeetingGenerator, project_relation_once: Once[str, _Measurement]
) -> None:
    measurement = await _measured(meeting_generator, project_relation_once)
    assert measurement.precision() >= PRECISION_FLOOR, measurement.wrong_conflicts()


async def test_충돌과_대체_관계의_재현율이_기준선_이상입니다(
    meeting_generator: LangChainMeetingGenerator, project_relation_once: Once[str, _Measurement]
) -> None:
    measurement = await _measured(meeting_generator, project_relation_once)
    assert measurement.recall() >= RECALL_FLOOR, measurement.missed_conflicts()
