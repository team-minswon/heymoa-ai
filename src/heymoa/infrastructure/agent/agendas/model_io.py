"""안건 확정 호출의 모델 입력 렌더와 출력 스키마입니다. 명제는 `P1…`, 안건은 정수 번호로 부릅니다."""

from collections import Counter
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Literal

from pydantic import BaseModel, ConfigDict, StrictStr

from heymoa.application.dto.agendas import (
    SettleAnswerDto,
    SettledAgendaDto,
    SettleProposalDto,
    SettleRequestDto,
)
from heymoa.domain.value_objects.language import Language
from heymoa.infrastructure.agent.analysis.outputs.summary_text import clean_summary_text

__all__ = ["SettleOutput", "SettlePhrases", "render_settle_request", "to_summary_answer"]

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

    def unknown_proposals(self, request: SettleRequestDto) -> tuple[str, ...]:
        """입력에 없는 명제 번호를 소속 순서대로 돌려줍니다. `to_answer` 가 그 소속만 깎습니다."""
        labels = {f"P{n}" for n in range(1, len(request.proposals) + 1)}
        return tuple(member.p for member in self.members if member.p not in labels)

    def to_answer(self, request: SettleRequestDto) -> SettleAnswerDto:
        """번호를 명제 id 로 되돌립니다. 없는 명제 번호의 소속은 버리고, 없는 안건 번호를 가리킨
        소속은 소속 없음으로 둡니다.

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


def to_summary_answer(
    output: SettleOutput, request: SettleRequestDto, *, language: Language
) -> SettleAnswerDto:
    """회의 뒤 SUMMARY의 새 제목만 거르고 저장 제목은 보존합니다.

    Args:
        language: 회의 언어입니다. 새 제목에서 이 언어와 다른 문자 체계의 문장을 지웁니다.

    Raises:
        ValueError: 새 제목을 거른 뒤 내용이 없거나 서로 다른 새 안건의 제목이 같습니다.
    """
    answer = output.to_answer(request)
    prior = {" ".join(title.split()): title for title, _ in request.prior_titles}
    answer = replace(
        answer,
        agendas=tuple(
            replace(a, title=_agenda_title(a.title, prior, language)) for a in answer.agendas
        ),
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


def _agenda_title(title: str, prior: dict[str, str], language: Language) -> str:
    # 저장된 제목을 되풀이한 답은 보존하고, 모델이 새로 쓴 제목만 거릅니다.
    if saved := prior.get(" ".join(title.split())):
        return saved
    shown = clean_summary_text(title, language)
    if title.strip() and not shown:
        raise ValueError("안건 제목을 거른 뒤 내용이 남지 않았습니다")
    return shown


@dataclass(frozen=True, slots=True)
class SettlePhrases:
    """확정 입력에 코드가 끼우는 문구입니다. 언어마다 `policies/phrases/<언어>.yml` 에서 읽습니다."""

    transcript: str
    proposals: str
    evidence_lines: str
    prior_agendas: str
    prior_members: str
    done: str
    none: str

    @staticmethod
    def names() -> tuple[str, ...]:
        """문구 파일에서 읽는 이름입니다. 필드 순서와 같습니다."""
        return tuple(f"agenda/{field}" for field in SettlePhrases.__dataclass_fields__)

    @classmethod
    def from_phrases(cls, phrases: Mapping[str, str]) -> "SettlePhrases":
        """Raises:
        KeyError: 그 언어의 문구 파일에 확정 문구가 빠졌습니다. 조립할 때 멈춥니다.
        """
        return cls(*(phrases[name] for name in cls.names()))


def render_settle_request(request: SettleRequestDto, phrases: SettlePhrases) -> str:
    """전사(회의 끝 마무리만) · 요약 목록 · 앞서 정한 안건과 소속 순으로 씁니다.

    개수를 머리에 두지 않습니다 — 명제가 늘 때마다 앞부분이 바뀌어 캐시가 깨집니다.
    """
    parts = [
        _transcript(request, phrases),
        _proposals(request, phrases),
        _prior(request, phrases) if request.prior_titles else "",
    ]
    return "\n\n".join(part for part in parts if part)


def _transcript(request: SettleRequestDto, phrases: SettlePhrases) -> str:
    if not request.transcript:
        return ""
    lines = "\n".join(f"{sequence} {text}" for sequence, text in request.transcript)
    return f"{phrases.transcript}\n{lines}"


def _proposals(request: SettleRequestDto, phrases: SettlePhrases) -> str:
    rows = (
        f"P{n} ({p.kind.value}) {p.content} — {phrases.evidence_lines} "
        f"{', '.join(str(s) for s in sorted(p.evidence_sequences))}"
        f"{'' if request.transcript else _evidence(p)}"
        for n, p in enumerate(request.proposals, start=1)
    )
    return f"{phrases.proposals}\n" + "\n".join(rows)


def _evidence(proposal: SettleProposalDto) -> str:
    """전사를 싣지 않을 때 근거 발화를 줄 옆에 붙입니다."""
    speaker = f"[{proposal.speaker}] " if proposal.speaker else ""
    return f" {speaker}{proposal.evidence_text}"


def _prior(request: SettleRequestDto, phrases: SettlePhrases) -> str:
    label = {p.id: f"P{n}" for n, p in enumerate(request.proposals, start=1)}
    rows = [
        f"{n}. {title}{f' {phrases.done}' if done else ''}"
        for n, (title, done) in enumerate(request.prior_titles, start=1)
    ]
    members = [f"{label[p]} → {n}" for p, n in request.prior_members if p in label]
    return (
        f"{phrases.prior_agendas}\n"
        + "\n".join(rows)
        + f"\n{phrases.prior_members}\n"
        + ("\n".join(members) or phrases.none)
    )
