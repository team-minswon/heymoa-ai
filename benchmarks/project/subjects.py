"""프로젝트 관계 자리의 기록 한 줄을 판정 단위로 풉니다.

두 끝은 id 대신 내용으로, 근거는 발화 번호로 보여 줍니다. id 그대로면 판정자가 무엇을 이었는지 못 읽습니다.
"""

from dataclasses import dataclass
from typing import Any

from benchmarks.experiment.recording import Row
from benchmarks.grading.models.judge import Subject
from benchmarks.grading.subjects import citation_numbers, utterance_line
from benchmarks.project.cases import RelationCase
from heymoa.application.dto.project_analysis.input import ApprovedItemDto

__all__ = ["project_relation_subjects"]

type _Json = dict[str, Any]


def project_relation_subjects(row: Row, case: RelationCase) -> tuple[Subject, ...]:
    """프로젝트 관계와 할 일 변경마다 하나입니다. 맥락은 번호 붙인 발화·이번 회의 명제·도착 항목입니다."""
    view = _RelationView.of(case)
    relations = tuple(
        Subject(f"relation-{index}", view.context, view.relation_output(relation))
        for index, relation in enumerate(row.get("relations", []))
    )
    changes = tuple(
        Subject(f"change-{index}", view.context, view.change_output(change))
        for index, change in enumerate(row.get("task_changes", []))
    )
    return relations + changes


@dataclass(frozen=True, slots=True)
class _RelationView:
    """케이스 입력의 발화 번호·명제 내용·도착 항목 내용과 그것으로 쓴 맥락입니다."""

    numbers: dict[str, int]
    proposals: dict[str, str]
    items: dict[str, str]
    context: str

    @classmethod
    def of(cls, case: RelationCase) -> "_RelationView":
        meeting = case.inputs.meeting
        context = (
            "## 회의 발화\n"
            + "\n".join(
                utterance_line(line.sequence, line.speaker_id, line.text)
                for line in meeting.utterances
            )
            + "\n\n## 이번 회의 명제\n"
            + "\n".join(f"- {item.kind}: {item.content}" for item in meeting.current_items)
            + "\n\n## 프로젝트 항목\n"
            + "\n".join(_approved_line(item) for item in case.inputs.targets)
        )
        return cls(
            {str(line.id): line.sequence for line in meeting.utterances},
            {str(item.reference.id): item.content for item in meeting.proposals},
            {str(item.reference.id): item.content for item in case.inputs.targets},
            context,
        )

    def relation_output(self, relation: _Json) -> str:
        return (
            f"[관계] {relation['kind']} ({relation['judgment']})\n"
            f"{self._ends(relation['source'], relation['target'])}\n이유: {relation['reason']}\n"
            f"조건: {relation['conditions'] or '없음'}\n"
            f"근거 줄: {citation_numbers(relation['citations'], self.numbers)}"
        )

    def change_output(self, change: _Json) -> str:
        return (
            f"[할 일 변경] {_task_fields(change)}\n"
            f"{self._ends(change['proposal'], change['target'])}\n이유: {change['reason']}\n"
            f"근거 줄: {citation_numbers(change['citations'], self.numbers)}"
        )

    def _ends(self, source: _Json, target: _Json) -> str:
        return (
            f"출발: {self.proposals.get(source['id'], source['id'])}\n"
            f"도착: {self.items.get(target['id'], target['id'])}"
        )


def _approved_line(item: ApprovedItemDto) -> str:
    status = f" (상태 {item.task_status})" if item.task_status else ""
    return f"- {item.kind}: {item.content}{status}"


def _task_fields(change: _Json) -> str:
    """바꾸자는 필드만 적습니다. 담당·기한 자리의 값이 null 이면 해제입니다."""
    parts = [f"상태 {change['status']}"] if change["status"] else []
    if (assignee := change["assignee"]) is not None:
        who = assignee["value"]
        parts.append(
            "담당 해제" if who is None else f"담당 {who.get('speaker_id') or who.get('id')}"
        )
    if (due := change["due"]) is not None:
        parts.append("기한 해제" if due["value"] is None else f"기한 {due['value']}")
    return ", ".join(parts)
