from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto
from heymoa.application.dto.meeting_analysis.meeting_links import AgendaLinkDto
from heymoa.application.identifiers.tsid import Tsid

__all__ = ["AgendaSectionDto", "SummaryResultDto", "SummarySentenceDto"]


@dataclass(frozen=True, slots=True)
class SummarySentenceDto:
    text: str
    proposals: tuple[ProposalReferenceDto, ...]

    def __post_init__(self) -> None:
        if not self.text.strip() or not self.proposals:
            raise ValueError("요약 문장에는 내용과 명제 참조가 필요합니다")


@dataclass(frozen=True, slots=True)
class AgendaSectionDto:
    """안건 하나의 요약입니다. 안건과 소속은 회의 뒤 확정이 정하고, 문장은 그 안건의 명제만 가리킵니다.

    이어 쓰는 안건은 `agenda_id`, 새 안건(확정 대신 개수로 자른 구간 포함)은 요청 안 임시 참조 `ref` 를
    정확히 하나 갖습니다.
    """

    ordinal: int
    """요약 안의 순서입니다. 보관과 화면 순서에만 쓰고 server 에는 싣지 않습니다."""
    agenda_id: Tsid | None
    ref: str | None
    title: str
    completed: bool
    members: tuple[ProposalReferenceDto, ...]
    """안건의 명제 전부입니다. 첫 인용 발화 순입니다."""
    description: tuple[SummarySentenceDto, ...]
    conclusions: tuple[SummarySentenceDto, ...]
    open_items: tuple[SummarySentenceDto, ...]
    summary: str | None = None
    """안건 한 줄 요약입니다. 결정 종합이 실패했거나 그 안건의 줄을 내지 않았으면 None 입니다."""

    def __post_init__(self) -> None:
        if self.ordinal < 1 or not self.title.strip():
            raise ValueError("안건 요약에는 양수 순번과 제목이 필요합니다")
        if (self.agenda_id is None) == (self.ref is None):
            raise ValueError("안건은 id 와 임시 참조 중 정확히 하나를 갖습니다")
        inside = set(self.members)
        if len(inside) != len(self.members):
            raise ValueError("안건의 명제가 중복됩니다")
        sentences = (*self.description, *self.conclusions, *self.open_items)
        if any(not set(s.proposals) <= inside for s in sentences):
            raise ValueError("안건 문장이 안건 밖 명제를 가리킵니다")


@dataclass(frozen=True, slots=True)
class SummaryResultDto:
    """회의 전체의 한 줄 요약과 결정, 안건마다의 요약입니다. 「안건 없음」 회의도 종합의 한 줄 요약과 결정은 있습니다.

    어느 안건에도 속하지 않는 명제가 있을 수 있습니다. 결정 문장은 안건 밖 명제도 가리킬 수 있습니다.
    """

    headline: str | None
    decisions: tuple[SummarySentenceDto, ...]
    sections: tuple[AgendaSectionDto, ...]
    as_of_sequence: int | None = None
    """고른 안건이 반영한 마지막 발화 sequence 입니다. 회의 뒤 확정이면 종료 경계, 회의 중 확정으로 물러섰으면 그 확정의 값입니다."""
    abstract: str | None = None
    agenda_links: tuple[AgendaLinkDto, ...] = ()

    def __post_init__(self) -> None:
        if self.abstract is not None and not self.abstract.strip():
            raise ValueError("회의 정리는 빈 문자열 대신 없음으로 둡니다")
        if [s.ordinal for s in self.sections] != list(range(1, len(self.sections) + 1)):
            raise ValueError("안건 순번은 1 부터 빈틈없이 이어져야 합니다")
        members = [ref for s in self.sections for ref in s.members]
        if len(set(members)) != len(members):
            raise ValueError("명제는 한 안건에만 놓입니다")
        if self.sections and (self.headline is None or not self.headline.strip()):
            raise ValueError("안건이 있으면 한 줄 요약이 있어야 합니다")
