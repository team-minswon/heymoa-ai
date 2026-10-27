"""관계·안건 후보의 모델 입력 번호와 구조화 출력을 정의합니다.

원본 참조는 application이 복원하고, 이 경계는 호출마다 유효한 번호만 출력 스키마에 둡니다.
"""

from collections.abc import Mapping
from typing import Any, Literal, cast

from pydantic import BaseModel, ConfigDict, Field, StrictStr, create_model, model_validator

from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkDraftDto,
    AgendaLinkInputDto,
    AgendaSketchDto,
    LinkCandidateInputDto,
    LinkEvidenceDto,
    LinkHypothesisDraftDto,
    LinkVerifyInputDto,
)
from heymoa.application.dto.meeting_analysis.relation_pairs import RelationTargetDto
from heymoa.domain.value_objects.meeting_link import LinkFate

__all__ = [
    "agenda_link_output",
    "link_candidate_output",
    "render_agenda_link",
    "render_link_candidates",
    "render_link_verify",
]

STRICT = ConfigDict(extra="forbid")
_NONE = "없음"
_FATE_NAMES: dict[LinkFate, str] = {
    LinkFate.SUPERSEDES: "대체",
    LinkFate.CONFLICTS_WITH: "충돌",
    LinkFate.CANCELS: "취소",
    LinkFate.RESOLVES: "해결",
    LinkFate.SUCCEEDS: "이어짐",
    LinkFate.NEW: "새항목",
}
_FATES = {name: fate for fate, name in _FATE_NAMES.items()}
_Fate = Literal["대체", "충돌", "취소", "해결", "이어짐", "새항목"]


class LinkCandidateItemOutput(BaseModel):
    model_config = STRICT
    p: StrictStr
    c: StrictStr
    reason: StrictStr
    fate: _Fate


class LinkCandidateOutput(BaseModel):
    """명제마다 하나: 이어지는 앞선 항목 번호(없으면 `없음`)와 관계 가설입니다."""

    model_config = STRICT
    items: list[LinkCandidateItemOutput]

    def to_drafts(self) -> tuple[LinkHypothesisDraftDto, ...]:
        return tuple(
            LinkHypothesisDraftDto(
                _number(item.p),
                None if item.c == _NONE else _number(item.c),
                _FATES[item.fate],
                item.reason,
            )
            for item in self.items
        )


class AgendaLinkPairOutput(BaseModel):
    model_config = STRICT
    b: StrictStr
    a: StrictStr
    grade: Literal["바로 앞 단계", "이른 단계", "무관"]
    reason: StrictStr
    against: StrictStr


class AgendaLinkOutput(BaseModel):
    """이번 안건마다 후보가 바로 앞·이른 단계·무관인지 판정한 결과입니다."""

    model_config = STRICT
    pairs: list[AgendaLinkPairOutput]

    def to_drafts(self) -> tuple[AgendaLinkDraftDto, ...]:
        return tuple(
            AgendaLinkDraftDto(
                _number(p.b), _number(p.a), p.grade == "바로 앞 단계", p.grade == "이른 단계"
            )
            for p in self.pairs
        )


def link_candidate_output(proposals: int, past: int) -> type[LinkCandidateOutput]:
    def require_proposals(output: LinkCandidateOutput) -> LinkCandidateOutput:
        if {item.p for item in output.items} != set(_names("P", proposals)):
            raise ValueError("관계 후보는 모든 명제에 답해야 합니다")
        return output

    item = create_model(
        "LinkCandidateItemOutput",
        __base__=LinkCandidateItemOutput,
        p=(_labels("P", proposals), ...),
        c=(Literal.__getitem__((*_names("C", past), _NONE)), ...),
    )
    return create_model(
        "LinkCandidateOutput",
        __base__=LinkCandidateOutput,
        __validators__={
            "require_proposals": cast(Any, model_validator(mode="after")(require_proposals))
        },
        items=(list[item], Field(min_length=proposals)),
    )


def agenda_link_output(inputs: AgendaLinkInputDto) -> type[AgendaLinkOutput]:
    expected = {(b, a) for b, here in enumerate(inputs.heres) for a in here.candidates}

    def require_pairs(output: AgendaLinkOutput) -> AgendaLinkOutput:
        found = {(_number(pair.b), _number(pair.a)) for pair in output.pairs}
        if not expected <= found:
            raise ValueError("안건 연결은 이번 안건의 모든 후보에 답해야 합니다")
        return output

    pair = create_model(
        "AgendaLinkPairOutput",
        __base__=AgendaLinkPairOutput,
        b=(_labels("B", len(inputs.heres)), ...),
        a=(_labels("A", len(inputs.pool)), ...),
    )
    return create_model(
        "AgendaLinkOutput",
        __base__=AgendaLinkOutput,
        __validators__={"require_pairs": cast(Any, model_validator(mode="after")(require_pairs))},
        pairs=(list[pair], Field(min_length=len(expected))),
    )


def render_link_candidates(
    inputs: LinkCandidateInputDto, *, labels: Mapping[str, str] | None = None
) -> str:
    lines = [
        _label(labels, "approved_heading", "[프로젝트 승격 항목 · 현재 승인판]")
        if any(item.note_id is None for item in inputs.past)
        else _label(labels, "past_heading", "[이전 회의 명제 · 현재보다 먼저 열린 회의 전체]")
    ]
    lines += [
        f"C{n} {_past_head(item)} {item.content}" for n, item in enumerate(inputs.past, start=1)
    ]
    lines.append("\n" + _label(labels, "current_heading", "[현재 회의 명제]"))
    for n, proposal in enumerate(inputs.proposals, start=1):
        lines.append(f"P{n} ({proposal.kind.value}) {proposal.content}")
        lines += [
            f"  {_label(labels, 'evidence', '근거')} {_evidence(e)}" for e in proposal.evidence
        ]
        lines.append(
            f"  {_label(labels, 'search_candidates', '검색 후보')}: {', '.join(f'C{i + 1}' for i in proposal.candidates)}"
        )
    return "\n".join(lines)


def render_link_verify(
    inputs: LinkVerifyInputDto, *, labels: Mapping[str, str] | None = None
) -> str:
    lines = []
    for n, hypothesis in enumerate(inputs.hypotheses, start=1):
        proposal, past = hypothesis.proposal, hypothesis.past
        lines.append(
            f"H{n} {_label(labels, 'hypothesis', '가설 관계')}: {_label(labels, 'fate/' + hypothesis.fate.value, _FATE_NAMES[hypothesis.fate])}"
        )
        lines.append(
            f"  {_label(labels, 'current_proposal', '현재 회의 명제')} ({proposal.kind.value}) {proposal.content}"
        )
        lines += [
            f"    {_label(labels, 'evidence', '근거')} {_evidence(e)}" for e in proposal.evidence
        ]
        target = (
            _label(labels, "approved_item", "프로젝트 승격 항목")
            if past.note_id is None
            else _label(labels, "past_proposal", "이전 회의 명제")
        )
        lines.append(f"  {target} {_past_head(past)} {past.content}")
        lines += [f"    {_label(labels, 'evidence', '근거')} {_evidence(e)}" for e in past.evidence]
    return "\n".join(lines)


def render_agenda_link(
    inputs: AgendaLinkInputDto, *, labels: Mapping[str, str] | None = None
) -> str:
    """앞선 안건은 한 번씩 적고, 이번 안건마다 볼 후보 번호를 붙입니다."""
    pool = "\n\n".join(
        f"A{n}\n{_sketch(sketch, labels)}" for n, sketch in enumerate(inputs.pool, start=1)
    )
    heres = "\n\n".join(
        f"B{n}\n{_sketch(here.sketch, labels)}\n  {_label(labels, 'candidates', '후보')}: "
        + ", ".join(f"A{i + 1}" for i in here.candidates)
        for n, here in enumerate(inputs.heres, start=1)
    )
    chains = "\n".join(" → ".join(f"A{index + 1}" for index in chain) for chain in inputs.chains)
    return f"{_label(labels, 'agenda_pool', '[후보 안건]')}\n{pool}\n\n{_label(labels, 'agenda_current', '[이번 안건]')}\n{heres}\n\n{_label(labels, 'chains', '[이미 이어진 사슬]')}\n{chains}"


def _past_head(item: RelationTargetDto) -> str:
    date = f", {item.started_at.date().isoformat()}" if item.started_at is not None else ""
    return f"({item.kind.value}{date})"


def _evidence(line: LinkEvidenceDto) -> str:
    return f"#{line.sequence} {line.speaker or '?'}: {line.text}"


def _sketch(agenda: AgendaSketchDto, labels: Mapping[str, str] | None) -> str:
    lines = [
        _label(labels, "agenda_order", "회의 {meeting_order}차 · {ordinal}번째 안건").format(
            meeting_order=agenda.meeting_order, ordinal=agenda.ordinal
        )
    ]
    if agenda.started_at is not None:
        lines.append(f"{_label(labels, 'date', '날짜')}: {agenda.started_at.date().isoformat()}")
    lines.append(f"{_label(labels, 'title', '제목')}: {agenda.title}")
    lines.extend(f"  - {line}" for line in agenda.lines)
    lines.extend(f"  {_label(labels, 'conclusion', '결론')}: {line}" for line in agenda.conclusions)
    lines.extend(
        f"  {_label(labels, 'open_question', '남은 질문')}: {line}" for line in agenda.open_items
    )
    return "\n".join(lines)


def _number(label: str) -> int:
    """`P3` 을 0 기반 위치 2 로 옮깁니다."""
    return int(label[1:]) - 1


def _names(prefix: str, count: int) -> tuple[str, ...]:
    return tuple(f"{prefix}{n}" for n in range(1, count + 1))


def _labels(prefix: str, count: int) -> Any:
    """입력 번호만 고를 수 있는 문자열 타입입니다. 스키마에서 enum 이 됩니다."""
    return Literal.__getitem__(_names(prefix, count))


def _label(labels: Mapping[str, str] | None, key: str, korean: str) -> str:
    return korean if labels is None else labels[f"code/meeting/input/{key}"]
