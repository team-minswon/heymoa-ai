from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.input import ProposalReferenceDto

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
    """안건 하나의 요약입니다. 안건은 경계 사이 명제의 발화 순 연속 구간이고, 문장은 그 구간의 명제만 가리킵니다."""

    ordinal: int
    title: str
    agenda: ProposalReferenceDto | None
    """구간 안의 AGENDA 명제입니다. 없으면 None 입니다."""
    members: tuple[ProposalReferenceDto, ...]
    """구간의 명제 전부입니다. 발화 순이고 AGENDA 명제도 들어 있습니다."""
    description: tuple[SummarySentenceDto, ...]
    conclusions: tuple[SummarySentenceDto, ...]
    open_items: tuple[SummarySentenceDto, ...]

    def __post_init__(self) -> None:
        if self.ordinal < 1 or not self.title.strip():
            raise ValueError("안건 요약에는 양수 순번과 제목이 필요합니다")
        inside = set(self.members)
        if not self.members or len(inside) != len(self.members):
            raise ValueError("안건의 명제가 비었거나 중복됩니다")
        if self.agenda is not None and self.agenda not in inside:
            raise ValueError("안건의 AGENDA 명제는 그 안건의 명제여야 합니다")
        sentences = (*self.description, *self.conclusions, *self.open_items)
        if any(not set(s.proposals) <= inside for s in sentences):
            raise ValueError("안건 문장이 안건 밖 명제를 가리킵니다")


@dataclass(frozen=True, slots=True)
class SummaryResultDto:
    """회의 전체의 한 줄 요약과 결정, 안건마다의 요약입니다. 안건이 없으면 셋 다 비어 있습니다."""

    headline: str | None
    decisions: tuple[SummarySentenceDto, ...]
    sections: tuple[AgendaSectionDto, ...]

    def __post_init__(self) -> None:
        if [s.ordinal for s in self.sections] != list(range(1, len(self.sections) + 1)):
            raise ValueError("안건 순번은 1 부터 빈틈없이 이어져야 합니다")
        members = [ref for s in self.sections for ref in s.members]
        if len(set(members)) != len(members):
            raise ValueError("명제는 한 안건에만 놓입니다")
        if (self.headline is None) != (not self.sections) or (self.decisions and not self.sections):
            raise ValueError(
                "한 줄 요약과 결정은 안건이 있을 때만, 한 줄 요약은 반드시 있어야 합니다"
            )
        if self.headline is not None and not self.headline.strip():
            raise ValueError("한 줄 요약이 비었습니다")
        if any(not set(s.proposals) <= set(members) for s in self.decisions):
            raise ValueError("결정 문장이 안건에 없는 명제를 가리킵니다")
