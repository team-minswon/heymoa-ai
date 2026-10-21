"""안건 확정 호출의 모델 입력 렌더와 출력 스키마입니다. 명제는 `P1…`, 안건은 정수 번호로 부릅니다."""

from collections import Counter
from collections.abc import Iterable
from dataclasses import replace
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, StrictStr, create_model

from heymoa.application.dto.agendas import (
    SettleAnswerDto,
    SettledAgendaDto,
    SettleProposalDto,
    SettleRequestDto,
)
from heymoa.infrastructure.agent.analysis.outputs.summary_text import clean_summary_text

__all__ = ["SettleOutput", "render_settle_request", "settle_output", "to_summary_answer"]

_STRICT = ConfigDict(extra="forbid")


class AgendaOutput(BaseModel):
    model_config = _STRICT
    id: int
    title: StrictStr
    status: Literal["DONE", "OPEN"]


class MemberOutput(BaseModel):
    model_config = _STRICT
    p: StrictStr
    agenda: int | None


class SettleOutput(BaseModel):
    """확정한 안건과 요약마다의 소속입니다."""

    model_config = _STRICT
    agendas: list[AgendaOutput]
    members: list[MemberOutput]

    def to_answer(self, request: SettleRequestDto) -> SettleAnswerDto:
        """번호를 명제 id 로 되돌립니다. 없는 안건 번호를 가리킨 소속은 소속 없음으로 둡니다.

        같은 번호를 두 번 내면 처음 것만 씁니다. 다시 부르지 않고 그 안건만 깎입니다.
        """
        first = {a.id: a for a in reversed(self.agendas) if a.title.strip()}
        selected = tuple(a for a in self.agendas if first.get(a.id) is a)
        _validate_new_titles((a.title for a in selected), request)
        numbers = set(first)
        by_label = {f"P{n}": p.id for n, p in enumerate(request.proposals, start=1)}
        return SettleAnswerDto(
            agendas=tuple(
                SettledAgendaDto(a.id, " ".join(a.title.split()), a.status == "DONE")
                for a in selected
            ),
            members=tuple(
                (by_label[m.p], m.agenda if m.agenda in numbers else None)
                for m in self.members
                if m.p in by_label
            ),
        )


def to_summary_answer(output: SettleOutput, request: SettleRequestDto) -> SettleAnswerDto:
    """회의 뒤 SUMMARY의 새 제목만 거르고 저장 제목은 보존합니다.

    Raises:
        ValueError: 새 제목을 거른 뒤 내용이 없거나 서로 다른 새 안건의 제목이 같습니다.
    """
    answer = output.to_answer(request)
    prior = {" ".join(title.split()): title for title, _ in request.prior_titles}
    answer = replace(
        answer,
        agendas=tuple(replace(a, title=_agenda_title(a.title, prior)) for a in answer.agendas),
    )
    _validate_new_titles((a.title for a in answer.agendas), request)
    return answer


def _validate_new_titles(titles: Iterable[str], request: SettleRequestDto) -> None:
    """저장 제목은 보존하고, 새로 이름 붙인 안건은 제목으로 구별돼야 합니다."""
    prior = Counter(" ".join(title.split()) for title, _ in request.prior_titles)
    seen: Counter[str] = Counter()
    for title in titles:
        normalized = " ".join(title.split())
        seen[normalized] += 1
        if seen[normalized] > max(1, prior[normalized]):
            raise ValueError("서로 다른 새 안건에 같은 제목을 붙였습니다")


def _agenda_title(title: str, prior: dict[str, str]) -> str:
    # 저장된 제목을 되풀이한 답은 보존하고, 모델이 새로 쓴 제목만 거릅니다.
    if saved := prior.get(" ".join(title.split())):
        return saved
    shown = clean_summary_text(title)
    if title.strip() and not shown:
        raise ValueError("안건 제목을 거른 뒤 내용이 남지 않았습니다")
    return shown


def settle_output(count: int) -> type[SettleOutput]:
    """입력 명제 `count` 개의 번호만 고를 수 있는 출력 모델입니다."""
    labels: Any = Literal.__getitem__(tuple(f"P{n}" for n in range(1, count + 1)))
    member = create_model("MemberOutput", __base__=MemberOutput, p=(labels, ...))
    return create_model("SettleOutput", __base__=SettleOutput, members=(list[member], ...))


def render_settle_request(request: SettleRequestDto) -> str:
    """전사(회의 끝 마무리만) · 요약 목록 · 앞서 정한 안건과 소속 순으로 씁니다.

    개수를 머리에 두지 않습니다 — 명제가 늘 때마다 앞부분이 바뀌어 캐시가 깨집니다.
    """
    parts = [
        _transcript(request),
        _proposals(request),
        _prior(request) if request.prior_titles else "",
    ]
    return "\n\n".join(part for part in parts if part)


def _transcript(request: SettleRequestDto) -> str:
    if not request.transcript:
        return ""
    return "전사:\n" + "\n".join(f"{sequence} {text}" for sequence, text in request.transcript)


def _proposals(request: SettleRequestDto) -> str:
    rows = (
        f"P{n} ({p.kind.value}) {p.content} — 근거 줄 "
        f"{', '.join(str(s) for s in sorted(p.evidence_sequences))}"
        f"{'' if request.transcript else _evidence(p)}"
        for n, p in enumerate(request.proposals, start=1)
    )
    return "요약:\n" + "\n".join(rows)


def _evidence(proposal: SettleProposalDto) -> str:
    """전사를 싣지 않을 때 근거 발화를 줄 옆에 붙입니다."""
    speaker = f"[{proposal.speaker}] " if proposal.speaker else ""
    return f" {speaker}{proposal.evidence_text}"


def _prior(request: SettleRequestDto) -> str:
    label = {p.id: f"P{n}" for n, p in enumerate(request.proposals, start=1)}
    rows = [
        f"{n}. {title}{' (완료)' if done else ''}"
        for n, (title, done) in enumerate(request.prior_titles, start=1)
    ]
    members = [f"{label[p]} → {n}" for p, n in request.prior_members if p in label]
    return (
        "앞서 정한 안건:\n"
        + "\n".join(rows)
        + "\n앞서 정한 소속:\n"
        + ("\n".join(members) or "(없음)")
    )
