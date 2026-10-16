"""회의 간 연결 세 호출(후보·검증·안건 이어짐)의 입력 렌더와 구조화 출력입니다.

입력 모양은 실험 채택 구성이 모델에 보인 것과 같습니다 — 바꾸면 측정이 무효가 됩니다. 이번 명제는 `P1`, 앞선 항목은
`C1`, 가설은 `H1`, 앞선 안건 후보는 `A1` 로 부르고, 스키마는 그 호출의 입력 번호만 enum 으로 받습니다. 관계 이름은
지시문의 한국어를 그대로 받고 안쪽 값(`LinkFate`)으로 옮기는 것은 이 파일이 합니다.
"""

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, StrictStr, create_model

from heymoa.application.dto.meeting_analysis.meeting_links import (
    AgendaLinkDraftDto,
    AgendaLinkInputDto,
    AgendaSketchDto,
    LinkAnswerDraftDto,
    LinkCandidateInputDto,
    LinkEvidenceDto,
    LinkHypothesisDraftDto,
    LinkVerifyInputDto,
    PastItemDto,
)
from heymoa.domain.value_objects.meeting_link import LinkAnswer, LinkCondition, LinkFate

__all__ = [
    "agenda_link_output",
    "link_candidate_output",
    "link_verify_output",
    "render_agenda_link",
    "render_link_candidates",
    "render_link_verify",
]

STRICT = ConfigDict(extra="forbid")
_NONE = "없음"
_FATE_NAMES: dict[LinkFate, str] = {
    LinkFate.SUPERSEDES: "대체",
    LinkFate.CANCELS: "취소",
    LinkFate.COMPLETES: "완료",
    LinkFate.RESOLVES: "해결",
    LinkFate.SUCCEEDS: "승계",
    LinkFate.DEPENDS_ON: "의존",
    LinkFate.REINFORCES: "보강",
    LinkFate.RESTATES: "재언급",
    LinkFate.NEW: "새항목",
}
_FATES = {name: fate for fate, name in _FATE_NAMES.items()}
_Fate = Literal["대체", "취소", "완료", "해결", "승계", "의존", "보강", "재언급", "새항목"]
_Answer = Literal["예", "아니오", "모름"]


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


class LinkVerifyItemOutput(BaseModel):
    model_config = STRICT
    h: StrictStr
    same_target: _Answer
    specific_target: _Answer
    team_decided: _Answer
    closed: _Answer
    same_event: _Answer
    state_changed: _Answer
    reason: StrictStr


class LinkVerifyOutput(BaseModel):
    """가설마다 조건 질문의 답입니다. 관계를 다시 고르지 않습니다."""

    model_config = STRICT
    answers: list[LinkVerifyItemOutput]

    def to_drafts(self) -> tuple[LinkAnswerDraftDto, ...]:
        return tuple(
            LinkAnswerDraftDto(
                _number(item.h),
                {
                    LinkCondition(name): LinkAnswer(value)
                    for name, value in item.model_dump(exclude={"h", "reason"}).items()
                },
                item.reason,
            )
            for item in self.answers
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
    item = create_model(
        "LinkCandidateItemOutput",
        __base__=LinkCandidateItemOutput,
        p=(_labels("P", proposals), ...),
        c=(Literal.__getitem__((*_names("C", past), _NONE)), ...),
    )
    return create_model(
        "LinkCandidateOutput", __base__=LinkCandidateOutput, items=(list[item], ...)
    )


def link_verify_output(hypotheses: int) -> type[LinkVerifyOutput]:
    item = create_model(
        "LinkVerifyItemOutput", __base__=LinkVerifyItemOutput, h=(_labels("H", hypotheses), ...)
    )
    return create_model("LinkVerifyOutput", __base__=LinkVerifyOutput, answers=(list[item], ...))


def agenda_link_output(heres: int, candidates: int) -> type[AgendaLinkOutput]:
    pair = create_model(
        "AgendaLinkPairOutput",
        __base__=AgendaLinkPairOutput,
        b=(_labels("B", heres), ...),
        a=(_labels("A", candidates), ...),
    )
    return create_model("AgendaLinkOutput", __base__=AgendaLinkOutput, pairs=(list[pair], ...))


def render_link_candidates(inputs: LinkCandidateInputDto) -> str:
    lines = ["[지난 회의 항목]"]
    lines += [
        f"C{n} {_past_head(item)} {item.content}" for n, item in enumerate(inputs.past, start=1)
    ]
    lines.append("\n[이번 회의 명제]")
    for n, proposal in enumerate(inputs.proposals, start=1):
        lines.append(f"P{n} ({proposal.kind.value}) {proposal.content}")
        lines += [f"  근거 {_evidence(e)}" for e in proposal.evidence]
        lines.append(f"  검색 후보: {', '.join(f'C{i + 1}' for i in proposal.candidates)}")
    return "\n".join(lines)


def render_link_verify(inputs: LinkVerifyInputDto) -> str:
    lines = []
    for n, hypothesis in enumerate(inputs.hypotheses, start=1):
        proposal, past = hypothesis.proposal, hypothesis.past
        lines.append(f"H{n} 가설 관계: {_FATE_NAMES[hypothesis.fate]}")
        lines.append(f"  이번 명제 ({proposal.kind.value}) {proposal.content}")
        lines += [f"    근거 {_evidence(e)}" for e in proposal.evidence]
        lines.append(f"  지난 항목 {_past_head(past)} {past.content}")
        lines += [f"    근거 {_evidence(e)}" for e in past.evidence]
    return "\n".join(lines)


def render_agenda_link(inputs: AgendaLinkInputDto) -> str:
    """앞선 안건은 한 번씩 적고, 이번 안건마다 볼 후보 번호를 붙입니다."""
    pool = "\n\n".join(f"A{n}\n{_sketch(sketch)}" for n, sketch in enumerate(inputs.pool, start=1))
    heres = "\n\n".join(
        f"B{n}\n{_sketch(here.sketch)}\n  후보: " + ", ".join(f"A{i + 1}" for i in here.candidates)
        for n, here in enumerate(inputs.heres, start=1)
    )
    chains = "\n".join(" → ".join(f"A{index + 1}" for index in chain) for chain in inputs.chains)
    return f"[후보 안건]\n{pool}\n\n[이번 안건]\n{heres}\n\n[이미 이어진 사슬]\n{chains}"


def _past_head(item: PastItemDto) -> str:
    return f"({item.kind.value}, {item.started_at.date().isoformat()})"


def _evidence(line: LinkEvidenceDto) -> str:
    return f"#{line.sequence} {line.speaker or '?'}: {line.text}"


def _sketch(agenda: AgendaSketchDto) -> str:
    lines = [f"회의 {agenda.meeting_order}차 · {agenda.ordinal}번째 안건"]
    if agenda.started_at is not None:
        lines.append(f"날짜: {agenda.started_at.date().isoformat()}")
    lines.append(f"제목: {agenda.title}")
    lines.extend(f"  - {line}" for line in agenda.lines)
    lines.extend(f"  결론: {line}" for line in agenda.conclusions)
    lines.extend(f"  남은 질문: {line}" for line in agenda.open_items)
    return "\n".join(lines)


def _number(label: str) -> int:
    """`P3` 을 0 기반 위치 2 로 옮깁니다."""
    return int(label[1:]) - 1


def _names(prefix: str, count: int) -> tuple[str, ...]:
    return tuple(f"{prefix}{n}" for n in range(1, count + 1))


def _labels(prefix: str, count: int) -> Any:
    """입력 번호만 고를 수 있는 문자열 타입입니다. 스키마에서 enum 이 됩니다."""
    return Literal.__getitem__(_names(prefix, count))
