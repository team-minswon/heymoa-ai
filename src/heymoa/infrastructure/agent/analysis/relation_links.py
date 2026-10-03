"""관계 다듬기 호출 셋(덩어리 다듬기·혼자인 명제 잇기·대표끼리 잇기)의 입력 렌더와 구조화 출력입니다.

명제는 호출 입력 순서의 번호 `P1` 로 부릅니다. 스키마는 자식 칸에 자식 번호만, 부모 칸에 부모 후보
번호만 enum 으로 받아 입력에 없는 번호를 낼 길을 막습니다. 종류·끝점이 정의에 맞는지는 application 이
봅니다. enum 필드에 `Field(description=…)` 을 달지 않습니다(`agenda.py` 와 같은 이유).
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, StrictInt, StrictStr, create_model

from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.refinement import (
    ChallengeDraftDto,
    LinkDraftDto,
    LinkDraftsDto,
    LinkInputDto,
)
from heymoa.application.policies.relations import RelationPolicy
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind, RelationJudgment
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.analysis.outputs.items import ItemListOutput

__all__ = ["link_output", "render_links"]

_STRICT = ConfigDict(extra="forbid")
_PREFIX = "P"


def _number(label: str | None) -> int | None:
    return None if label is None else int(label[1:])


class ParentOutput(BaseModel):
    """자식 하나의 부모입니다. 부모가 없으면 parent·kind 를 null 로 둡니다."""

    model_config = _STRICT
    child: StrictStr
    parent: StrictStr | None
    kind: StrictStr | None
    judgment: RelationJudgment
    reason: StrictStr
    citations: list[StrictInt]

    def to_draft(self) -> LinkDraftDto:
        return LinkDraftDto(
            _number(self.child) or 0,
            _number(self.parent),
            self.kind,
            self.judgment,
            self.reason,
            tuple(self.citations),
        )


class ChallengeOutput(BaseModel):
    """source 가 target 의 사실성이나 적용 가능성에 반대 근거를 댑니다."""

    model_config = _STRICT
    source: StrictStr
    target: StrictStr
    reason: StrictStr
    citations: list[StrictInt]

    def to_draft(self) -> ChallengeDraftDto:
        return ChallengeDraftDto(
            _number(self.source) or 0, _number(self.target) or 0, self.reason, tuple(self.citations)
        )


class LinksOutput(ItemListOutput):
    """자식마다 부모 하나와, 부모 관계가 아닌 반박입니다. 항목 하나가 스키마를 어기면 그것만 버립니다."""

    model_config = _STRICT
    parents: list[ParentOutput]
    challenges: list[ChallengeOutput]

    def to_drafts(self) -> LinkDraftsDto:
        return LinkDraftsDto(
            tuple(p.to_draft() for p in self.parents),
            tuple(c.to_draft() for c in self.challenges),
            len(self.rejected_fields()),
        )


def link_output(call: LinkInputDto) -> type[LinksOutput]:
    """이 호출의 자식·부모 후보 번호만 고르는 출력 모델입니다."""
    label = {p.reference: f"{_PREFIX}{n}" for n, p in enumerate(call.proposals, start=1)}
    kinds = tuple(kind.value for kind in MeetingRelationKind if kind.is_parent())
    parent = create_model(
        "ParentOutput",
        __base__=ParentOutput,
        child=(_choice(label[r] for r in call.children), ...),
        parent=(_choice(label[r] for r in call.parents) | None, ...),
        kind=(_choice(kinds) | None, ...),
    )
    every = _choice(label.values())
    challenge = create_model(
        "ChallengeOutput", __base__=ChallengeOutput, source=(every, ...), target=(every, ...)
    )
    return create_model(
        "LinksOutput",
        __base__=LinksOutput,
        parents=(list[parent], ...),
        challenges=(list[challenge], ...),
    )


def _choice(values: Any) -> Any:
    """주어진 값만 고를 수 있는 문자열 타입입니다. 스키마에서 enum 이 됩니다."""
    return Literal.__getitem__(tuple(dict.fromkeys(values)))


def render_links(call: LinkInputDto, policy: RelationPolicy) -> str:
    """관계 종류의 정의·명제·자식·부모 후보·초안·근거 발화를 싣습니다."""
    meeting = call.meeting
    label = {p.reference: f"{_PREFIX}{n}" for n, p in enumerate(call.proposals, start=1)}
    numbers = meeting.utterance_numbers()
    cited = {c.segment_id for p in call.proposals for c in p.citations}
    names = {s.id: s.name for s in meeting.speakers}
    lines = ["[관계 종류] 출발이 자식, 도착이 부모입니다", *_kind_lines(policy), "[명제]"]
    lines += [
        f"{label[p.reference]} ({p.kind.value}) {p.content}  근거 발화 "
        f"{sorted(numbers.number_of(c.segment_id) for c in p.citations if c.segment_id in numbers)}"
        for p in call.proposals
    ]
    lines.append("[부모를 정할 명제] 명제마다 쓸 수 있는 부모 관계와 그 부모의 종류입니다")
    kinds = {p.reference: p.kind for p in call.proposals}
    lines += [
        f"{label[r]} ({kinds[r].value}): {_parent_kinds(policy, kinds[r])}" for r in call.children
    ]
    lines.append(f"[부모 후보] {_labels(label, call.parents)}")
    if call.drafts:
        lines.append("[실시간 초안 관계]")
        lines += [f"{label[r.source]} {r.kind.value} {label[r.target]}" for r in call.drafts]
    lines.append("[근거 발화]")
    lines += [
        f"#{number} {names.get(u.speaker_id or '') or '?'}: {u.text}"
        for number, u in enumerate(meeting.utterances, start=1)
        if u.id in cited
    ]
    return "\n".join(lines)


def _kind_lines(policy: RelationPolicy) -> list[str]:
    lines = []
    for kind in MeetingRelationKind:
        rule = policy.rule(kind.value)
        role = "부모 관계" if kind.is_parent() else "곁가지(challenges 칸)"
        lines.append(
            f"- {kind.value}({rule.label}, {role}): {rule.definition} 성립: {rule.holds} "
            f"불성립: {rule.not_holds} 반례: {rule.counter_example} "
            f"출발 {'·'.join(sorted(rule.sources))} → 도착 {'·'.join(sorted(rule.targets))}"
            + (" (같은 종류끼리만)" if rule.same_kind_only else "")
        )
    return lines


def _parent_kinds(policy: RelationPolicy, child: ProposalKind) -> str:
    """이 종류의 자식이 가질 수 있는 부모 관계마다 도착 종류입니다. 같은 종류끼리만이면 자기 종류뿐입니다."""
    found = [
        f"{name}→{'·'.join(sorted(t.value for t in rule.targets if rule.accepts(child, t)))}"
        for name, rule in policy.for_source(child)
        if MeetingRelationKind(name).is_parent()
    ]
    return ", ".join(found) or "없음"


def _labels(
    label: dict[ProposalReferenceDto, str], references: tuple[ProposalReferenceDto, ...]
) -> str:
    return " ".join(label[r] for r in references)
