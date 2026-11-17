"""회의 → 프로젝트 관계 기록을 케이스 `expect/` 에 비추는 규칙 층입니다.

기대 키의 뜻은 각 기대 파일의 `expectKeys` 가 정본이고, 모양은 읽을 때 `ProjectRelationExpectation` 이 확인합니다.
쌍은 (회의 명제 id, 승인 항목 id) 문자열이고 전체 문자열로 비교합니다. 기록은 자리가 남긴 JSON 모양
(`MeetingProjectRelation`·`TaskChange` 의 필드)을 읽습니다.
"""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from benchmarks.experiment.recording import Row
from benchmarks.grading.rule_checks import Findings, RuleCheck, check_rules, skip_rules
from benchmarks.project.cases import RelationCase
from benchmarks.project.expectations import (
    AssigneeExpectation,
    ChangeExpectation,
    FieldsExpectation,
    PairExpectation,
    ProjectRelationExpectation,
)
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.domain.value_objects.relations.project_relation import ProjectRelationKind

__all__ = ["check_relation_row", "relation_rejections"]

type _Pair = tuple[str, str]
type _Json = dict[str, Any]

_CHANGE_FIELDS = ("status", "assignee", "due")
_NOT_EXACT = "정확 일치를 요구하지 않습니다"


@dataclass(frozen=True, slots=True)
class _Recorded:
    """기록 한 줄과 케이스 기대를 규칙이 읽는 모양으로 편 것입니다."""

    relations: tuple[_Json, ...]
    changes: tuple[_Json, ...]
    expectation: ProjectRelationExpectation
    utterances: frozenset[str]
    proposal_kinds: dict[str, ProposalKind]
    note_id: str

    @classmethod
    def of(cls, row: Row, case: RelationCase) -> "_Recorded":
        meeting = case.inputs.meeting
        return cls(
            tuple(row["relations"]),
            tuple(row["task_changes"]),
            case.expectation,
            frozenset(str(line.id) for line in meeting.utterances),
            {str(item.reference.id): item.kind for item in meeting.proposals},
            str(meeting.note_id),
        )

    @property
    def pairs(self) -> tuple[PairExpectation, ...]:
        return self.expectation.relations.pairs

    def relations_for(self, pair: PairExpectation) -> tuple[_Json, ...]:
        """기대 쌍 하나에 낸 관계입니다. 종류가 달라도 같은 쌍이면 모읍니다."""
        return tuple(
            relation for relation in self.relations if _pair_of(relation, "source") == pair.pair
        )


def check_relation_row(row: Row, case: RelationCase) -> tuple[RuleCheck, ...]:
    """기록 한 줄의 규칙 판정입니다. 자리가 터진 줄은 모든 규칙이 미적용입니다."""
    if not row.get("ok"):
        return skip_rules(_RULES, f"실행 실패: {row.get('error')}")
    if "links" in row:
        return skip_rules(
            _RULES, "옛 프로젝트 관계 정답은 현재 강한 관계·이어짐 정의에 적용하지 않습니다"
        )
    return check_rules(_RULES, _Recorded.of(row, case))


def relation_rejections(row: Row, case: RelationCase) -> tuple[tuple[str, ...], ...]:
    """관계마다 판정자에게 보내기 전에 거를 사유입니다. `row["relations"]` 순서이고 비었으면 통과입니다.

    허용 방향(지금 정의 버전일 때만)과 입력 밖 인용을 봅니다. 줄 전체 규칙(`definition_accepts`·`citations_in_input`)과
    같은 판정을 관계 하나씩 냅니다.
    """
    if "links" in row:
        return ()
    recorded = _Recorded.of(row, case)
    return tuple(
        tuple(
            reason
            for reason in (
                _accepts_violation(recorded, relation),
                _outside_violation(recorded, relation),
            )
            if reason
        )
        for relation in recorded.relations
    )


def _pair_of(item: _Json, source: str) -> _Pair:
    return item[source]["id"], item["target"]["id"]


def _label(pair: _Pair) -> str:
    return f"{pair[0]}→{pair[1]}"


def _required_pairs(recorded: _Recorded) -> Findings:
    required = [pair for pair in recorded.pairs if pair.required]
    missing = tuple(_label(pair.pair) for pair in required if not recorded.relations_for(pair))
    return Findings(missing, len(required), "필수 쌍이 없습니다")


def _pair_kinds(recorded: _Recorded) -> Findings:
    """기대 쌍에 낸 관계는 필수든 선택이든 적힌 종류 중 하나여야 합니다."""
    emitted = [
        (pair, relation) for pair in recorded.pairs for relation in recorded.relations_for(pair)
    ]
    wrong = tuple(
        f"{_label(pair.pair)}: {relation['kind']}"
        for pair, relation in emitted
        if relation["kind"] not in pair.kinds
    )
    return Findings(wrong, len(emitted), "기대 쌍에 낸 관계가 없습니다")


def _pair_judgments(recorded: _Recorded) -> Findings:
    emitted = [
        (pair, relation) for pair in recorded.pairs for relation in recorded.relations_for(pair)
    ]
    wrong = tuple(
        f"{_label(pair.pair)}: {relation['judgment']}"
        for pair, relation in emitted
        if relation["judgment"] not in pair.judgments
    )
    return Findings(wrong, len(emitted), "기대 쌍에 낸 관계가 없습니다")


def _pair_citations(recorded: _Recorded) -> Findings:
    """필수 쌍에 낸 관계는 `citations_any` 중 한 발화 이상을 인용해야 합니다."""
    emitted = [
        (pair, relation)
        for pair in recorded.pairs
        if pair.required
        for relation in recorded.relations_for(pair)
    ]
    uncited = tuple(
        _label(pair.pair)
        for pair, relation in emitted
        if not set(relation["citations"]) & set(pair.citations_any)
    )
    return Findings(uncited, len(emitted), "필수 쌍에 낸 관계가 없습니다")


def _forbidden_pairs(recorded: _Recorded) -> Findings:
    """금지 쌍은 방향·종류와 무관합니다."""
    forbid = {frozenset(pair) for pair in recorded.expectation.relations.forbid}
    hits = tuple(
        _label(_pair_of(relation, "source"))
        for relation in recorded.relations
        if frozenset(_pair_of(relation, "source")) in forbid
    )
    return Findings(hits, len(forbid), "금지 쌍이 없습니다")


def _exact_pairs(recorded: _Recorded) -> Findings:
    allowed = {pair.pair for pair in recorded.pairs}
    extra = tuple(
        _label(_pair_of(relation, "source"))
        for relation in recorded.relations
        if _pair_of(relation, "source") not in allowed
    )
    return Findings(extra, int(recorded.expectation.relations.exact_pairs), _NOT_EXACT)


def _citations_in_input(recorded: _Recorded) -> Findings:
    items = (*recorded.relations, *recorded.changes)
    outside = tuple(
        sorted({cited for item in items for cited in _outside_citations(recorded, item)})
    )
    return Findings(outside, len(items), "인용할 산출이 없습니다")


def _outside_citations(recorded: _Recorded, item: _Json) -> set[str]:
    return set(item["citations"]) - recorded.utterances


def _outside_violation(recorded: _Recorded, item: _Json) -> str | None:
    outside = sorted(_outside_citations(recorded, item))
    return f"입력 밖 발화를 인용했습니다: {', '.join(outside)}" if outside else None


def _task_changes(recorded: _Recorded) -> Findings:
    expected = recorded.expectation.task_changes.changes
    failures = tuple(
        failure for change in expected if (failure := _change_failure(recorded, change))
    )
    return Findings(failures, len(expected), "기대 변경이 없습니다")


def _change_failure(recorded: _Recorded, expected: ChangeExpectation) -> str | None:
    """기대 변경 하나가 기록에 없거나 필드·인용이 다르면 그 사유입니다. 선별이 쌍마다 변경을 하나만 남깁니다."""
    label = _label(expected.pair)
    found = [change for change in recorded.changes if _pair_of(change, "proposal") == expected.pair]
    if not found:
        return f"{label}: 변경이 없습니다"
    wrong = [
        name
        for name in expected.fields.written_fields
        if not _FIELD_MATCHES[name](recorded, found[0], expected.fields)
    ]
    if wrong:
        return f"{label}: {', '.join(wrong)} 가 다릅니다"
    wanted = expected.citations_any
    if wanted and not set(found[0]["citations"]) & set(wanted):
        return f"{label}: 기대 발화를 인용하지 않았습니다"
    return None


def _status_matches(recorded: _Recorded, change: _Json, fields: FieldsExpectation) -> bool:
    """상태는 값 그대로 비교합니다."""
    return bool(change["status"] == fields.status)


def _due_matches(recorded: _Recorded, change: _Json, fields: FieldsExpectation) -> bool:
    """기한은 바꾸자는 자리(`{"value": …}`)가 있고 그 값이 같아야 합니다."""
    proposed = change.get("due")
    return proposed is not None and bool(proposed["value"] == fields.due)


def _assignee_field_matches(recorded: _Recorded, change: _Json, fields: FieldsExpectation) -> bool:
    """담당은 바꾸자는 자리(`{"value": …}`)가 있고 그 담당이 기대와 같아야 합니다."""
    proposed = change.get("assignee")
    return proposed is not None and _assignee_matches(recorded, proposed["value"], fields.assignee)


_FIELD_MATCHES: dict[str, Callable[[_Recorded, _Json, FieldsExpectation], bool]] = {
    "status": _status_matches,
    "assignee": _assignee_field_matches,
    "due": _due_matches,
}


def _assignee_matches(
    recorded: _Recorded, proposed: _Json | None, expected: AssigneeExpectation | None
) -> bool:
    """기대의 `SPEAKER_LABEL(noteId,label)` 은 이 회의 화자 담당입니다. 해제는 null 끼리 같습니다."""
    if expected is None or proposed is None:
        return expected is None and proposed is None
    return expected.note_id == recorded.note_id and proposed.get("speaker_id") == expected.label


def _exact_changes(recorded: _Recorded) -> Findings:
    """기대 밖 할 일의 변경과, 기대 변경이 적지 않은 필드를 바꾼 것을 금지합니다."""
    task_changes = recorded.expectation.task_changes
    fields = {change.pair: set(change.fields.written_fields) for change in task_changes.changes}
    extra = []
    for change in recorded.changes:
        pair = _pair_of(change, "proposal")
        touched = {name for name in _CHANGE_FIELDS if change[name] is not None}
        if pair not in fields:
            extra.append(f"{_label(pair)}: 기대하지 않은 변경")
        elif surplus := sorted(touched - fields[pair]):
            extra.append(f"{_label(pair)}: {', '.join(surplus)} 를 바꿨습니다")
    return Findings(tuple(extra), int(task_changes.exact_changes), _NOT_EXACT)


def _definition_accepts(recorded: _Recorded) -> Findings:
    """기록한 정의 버전이 지금 정의와 같을 때만 허용 방향을 봅니다. 옛 버전의 허용 표는 코드에 없습니다."""
    current = [relation for relation in recorded.relations if _is_current_definition(relation)]
    wrong = tuple(
        found for relation in current if (found := _accepts_violation(recorded, relation))
    )
    return Findings(wrong, len(current), "지금 정의 버전으로 기록한 관계가 없습니다")


def _is_current_definition(relation: _Json) -> bool:
    return bool(
        relation["definition_version"] == ProjectRelationKind(relation["kind"]).definition.version
    )


def _accepts_violation(recorded: _Recorded, relation: _Json) -> str | None:
    """지금 정의가 이 명제 종류 짝을 받지 않으면 사유입니다. 옛 정의 버전이거나 출발이 입력에 없으면 보지 않습니다."""
    source_kind = recorded.proposal_kinds.get(relation["source"]["id"])
    if source_kind is None or not _is_current_definition(relation):
        return None
    kind = ProjectRelationKind(relation["kind"])
    if kind.accepts(source_kind, ProposalKind(relation["target_kind"])):
        return None
    return f"{relation['kind']}: {_label(_pair_of(relation, 'source'))}"


_RULES: dict[str, Callable[[_Recorded], Findings]] = {
    "required_pairs": _required_pairs,
    "pair_kinds": _pair_kinds,
    "pair_judgments": _pair_judgments,
    "pair_citations": _pair_citations,
    "forbidden_pairs": _forbidden_pairs,
    "exact_pairs": _exact_pairs,
    "citations_in_input": _citations_in_input,
    "task_changes": _task_changes,
    "exact_changes": _exact_changes,
    "definition_accepts": _definition_accepts,
}
