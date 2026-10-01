from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from heymoa.application.dto.meeting_analysis.input import MeetingInput, ProposalReference
from heymoa.domain.value_objects.meeting_relation import MeetingRelationKind
from heymoa.domain.value_objects.meeting_summary import CONCLUSION_KINDS
from heymoa.domain.value_objects.proposal import ProposalKind

if TYPE_CHECKING:
    from heymoa.application.dto.meeting_analysis.result import RelationResult

__all__ = [
    "ActionSlot",
    "AgendaDraft",
    "ClusterMember",
    "ClusterSentence",
    "ClusterSentenceDraft",
    "ClusterSet",
    "ClusterSignals",
    "DecisionSlot",
    "IssueSlot",
    "MeetingCluster",
    "ParagraphDraft",
    "ParagraphSlots",
    "RelationKey",
    "SentenceDraft",
    "SummaryDrafts",
    "SummaryInput",
    "SummaryParagraph",
    "SummaryResult",
    "SummarySentence",
]


@dataclass(frozen=True, slots=True)
class RelationKey:
    """같은 실행의 RELATIONS 결과 안에서 관계 하나를 가리키는 삼중항입니다. 관계에는 식별자가 없습니다."""

    source: ProposalReference
    target: ProposalReference
    kind: MeetingRelationKind

    def __post_init__(self) -> None:
        if self.source == self.target:
            raise ValueError("관계 참조의 양 끝은 서로 다른 명제여야 합니다")


@dataclass(frozen=True, slots=True)
class ClusterMember:
    proposal: ProposalReference
    kind: ProposalKind
    uncertain: bool
    """UNCERTAIN 판정 관계로만 클러스터에 들어온 구성원입니다."""


@dataclass(frozen=True, slots=True)
class ClusterSignals:
    """리드가 어느 클러스터를 먼저 말할지 고르는 재료입니다. 코드가 세고 모델은 고르지 않습니다."""

    proposals: int
    conclusions: int
    open: int
    agenda_sequence: int | None
    """뿌리 안건의 첫 인용 발화 sequence 입니다. 뿌리가 없거나 안건에 인용이 없으면 None 입니다."""

    def __post_init__(self) -> None:
        if min(self.proposals, self.conclusions, self.open) < 0:
            raise ValueError("클러스터 신호는 음수일 수 없습니다")
        if self.conclusions + self.open > self.proposals:
            raise ValueError("결론과 미결은 구성원 수를 넘을 수 없습니다")
        if self.agenda_sequence is not None and self.agenda_sequence < 1:
            raise ValueError("안건 발화 sequence 는 양수여야 합니다")


@dataclass(frozen=True, slots=True)
class MeetingCluster:
    """안건 하나를 뿌리로 한 묶음이거나 어느 안건에도 닿지 않는 연결 성분입니다. 뿌리는 구성원이 아닙니다.

    큰 묶음을 주제로 나누면 같은 안건이 여러 묶음의 뿌리가 됩니다(하위 주제). 묶음은 안건 후보이고,
    안건 명제로 올리는 것은 서버의 승인 흐름입니다.
    """

    ordinal: int
    agenda: ProposalReference | None
    members: tuple[ClusterMember, ...]
    relations: tuple[RelationKey, ...]
    also: tuple[ProposalReference, ...]
    """다른 클러스터에 놓였지만 이 안건에도 속하는 명제입니다."""
    signals: ClusterSignals
    center: ProposalReference | None = None
    """묶음의 가운데 노드입니다. 안건이 있으면 안건, 없으면 관계를 가장 많이 맺은 결정·이슈, 없으면 None."""

    def __post_init__(self) -> None:
        nodes = {member.proposal for member in self.members}
        if self.ordinal < 1 or not self.members:
            raise ValueError("클러스터에는 양수 순번과 구성원이 필요합니다")
        if len(nodes) != len(self.members) or self.agenda in nodes or nodes & set(self.also):
            raise ValueError("클러스터 구성원이 중복되거나 뿌리·다중 소속과 겹칩니다")
        if self.agenda is not None and self.center != self.agenda:
            raise ValueError("뿌리 안건이 있으면 가운데는 안건입니다")
        if self.center is not None and self.center not in self.references:
            raise ValueError("가운데는 클러스터 안 노드여야 합니다")
        if self.agenda is None and not self.relations and self.center is not None:
            raise ValueError("관계 없는 묶음에는 가운데가 없습니다")
        if self.agenda is None and self.signals.agenda_sequence is not None:
            raise ValueError("뿌리 없는 클러스터에는 안건 발화 순이 없습니다")
        conclusions = sum(member.kind in CONCLUSION_KINDS for member in self.members)
        if (self.signals.proposals, self.signals.conclusions) != (len(self.members), conclusions):
            raise ValueError("클러스터 신호가 구성원과 다릅니다")
        if len(set(self.relations)) != len(self.relations) or any(
            key.source not in self.references or key.target not in self.references
            for key in self.relations
        ):
            raise ValueError("클러스터 관계가 중복되거나 클러스터 밖을 가리킵니다")

    @property
    def references(self) -> frozenset[ProposalReference]:
        nodes = {member.proposal for member in self.members}
        return frozenset(nodes if self.agenda is None else nodes | {self.agenda})


@dataclass(frozen=True, slots=True)
class ClusterSet:
    """철회를 뺀 모든 명제가 어느 클러스터엔가 있습니다. 마지막은 관계 없는 명제 묶음일 수 있습니다."""

    clusters: tuple[MeetingCluster, ...]

    def __post_init__(self) -> None:
        if [cluster.ordinal for cluster in self.clusters] != list(range(1, len(self.clusters) + 1)):
            raise ValueError("클러스터 순번은 1 부터 빈틈없이 이어져야 합니다")
        members = [member.proposal for cluster in self.clusters for member in cluster.members]
        agendas = {cluster.agenda for cluster in self.clusters if cluster.agenda is not None}
        if len(set(members)) != len(members) or agendas & set(members):
            raise ValueError("명제는 한 클러스터에만 놓입니다")
        if any(ref not in set(members) for cluster in self.clusters for ref in cluster.also):
            raise ValueError("다중 소속은 다른 클러스터의 구성원을 가리켜야 합니다")


@dataclass(frozen=True, slots=True)
class ClusterSentence:
    """헤드라인과 리드 문장입니다. 어느 클러스터를 말하는지 순번이 하나 이상 붙습니다."""

    text: str
    clusters: tuple[int, ...]

    def __post_init__(self) -> None:
        if not self.text.strip() or not self.clusters or min(self.clusters) < 1:
            raise ValueError("문장에는 내용과 클러스터 순번이 필요합니다")


@dataclass(frozen=True, slots=True)
class SummarySentence:
    text: str
    proposals: tuple[ProposalReference, ...]
    relations: tuple[RelationKey, ...]

    def __post_init__(self) -> None:
        if not self.text.strip() or not self.proposals:
            raise ValueError("요약 문장에는 내용과 명제 참조가 필요합니다")


@dataclass(frozen=True, slots=True)
class DecisionSlot:
    proposal: ProposalReference
    insights: tuple[ProposalReference, ...]


@dataclass(frozen=True, slots=True)
class ActionSlot:
    proposal: ProposalReference
    progress: tuple[ProposalReference, ...]


@dataclass(frozen=True, slots=True)
class IssueSlot:
    proposal: ProposalReference
    background: tuple[ProposalReference, ...]
    resolved_by: tuple[ProposalReference, ...]


@dataclass(frozen=True, slots=True)
class ParagraphSlots:
    """단락의 골격입니다. 관계로 자리를 잡고, 어느 관계에도 안 붙은 인사이트·현황은 observations 입니다."""

    decisions: tuple[DecisionSlot, ...]
    actions: tuple[ActionSlot, ...]
    issues: tuple[IssueSlot, ...]
    observations: tuple[ProposalReference, ...]

    @property
    def references(self) -> frozenset[ProposalReference]:
        return frozenset(
            [slot.proposal for slot in self.decisions]
            + [ref for slot in self.decisions for ref in slot.insights]
            + [slot.proposal for slot in self.actions]
            + [ref for slot in self.actions for ref in slot.progress]
            + [slot.proposal for slot in self.issues]
            + [ref for slot in self.issues for ref in slot.background + slot.resolved_by]
            + list(self.observations)
        )


@dataclass(frozen=True, slots=True)
class SummaryParagraph:
    ordinal: int
    topic: str
    slots: ParagraphSlots
    sentences: tuple[SummarySentence, ...]
    open: tuple[ProposalReference, ...]
    """결론 없이 남은 질문·이슈입니다. 서술이 아니라 참조입니다."""

    def __post_init__(self) -> None:
        if self.ordinal < 1 or not self.topic.strip():
            raise ValueError("단락에는 양수 순번과 주제가 필요합니다")

    def require_within(self, cluster: MeetingCluster) -> None:
        """단락의 모든 참조가 짝 클러스터 안을 가리키는지 검사합니다."""
        inside = cluster.references
        relations = set(cluster.relations)
        if self.ordinal != cluster.ordinal or len(self.open) != cluster.signals.open:
            raise ValueError("단락과 클러스터의 순번·미결 수가 다릅니다")
        if not (self.slots.references | set(self.open)) <= inside:
            raise ValueError("골격과 미결이 클러스터 밖 명제를 가리킵니다")
        for sentence in self.sentences:
            if not set(sentence.proposals) <= inside or not set(sentence.relations) <= relations:
                raise ValueError("요약 문장이 클러스터 밖 명제·관계를 가리킵니다")


@dataclass(frozen=True, slots=True)
class SummaryResult:
    """클러스터 골격(코드)과 그 위의 서술(모델)입니다. 클러스터가 없으면 서술도 없습니다."""

    clustering: ClusterSet
    headline: ClusterSentence | None
    lead: tuple[ClusterSentence, ...]
    paragraphs: tuple[SummaryParagraph, ...]

    def __post_init__(self) -> None:
        clusters = self.clustering.clusters
        if (self.headline is None) != (not clusters) or (self.lead and not clusters):
            raise ValueError("헤드라인과 리드는 클러스터가 있을 때만, 그리고 반드시 있어야 합니다")
        if len(self.paragraphs) != len(clusters):
            raise ValueError("단락은 클러스터마다 하나여야 합니다")
        ordinals = {cluster.ordinal for cluster in clusters}
        sentences = self.lead if self.headline is None else (self.headline, *self.lead)
        if any(not set(sentence.clusters) <= ordinals for sentence in sentences):
            raise ValueError("헤드라인·리드가 없는 클러스터를 가리킵니다")
        for paragraph, cluster in zip(self.paragraphs, clusters, strict=True):
            paragraph.require_within(cluster)


@dataclass(frozen=True, slots=True)
class SummaryInput:
    """요약 생성에 들어가는 것 전부입니다. 관계는 클러스터가 참조하는 이유·판단을 갖고 있습니다."""

    meeting: MeetingInput
    relations: RelationResult
    clustering: ClusterSet
    splittable: frozenset[int] = frozenset()
    """주제로 나눠도 되는 묶음의 순번입니다. 상한(정책)을 넘는 묶음이며, 나눌지는 모델이 정합니다."""


# 모델이 낸 것을 라벨·번호 그대로 옮긴 초안입니다. 해석과 검증은 application 이 합니다.
@dataclass(frozen=True, slots=True)
class ClusterSentenceDraft:
    text: str
    clusters: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class SentenceDraft:
    text: str
    proposals: tuple[str, ...]
    relations: tuple[int, ...]


@dataclass(frozen=True, slots=True)
class ParagraphDraft:
    """묶음 하나의 단락입니다. 나눠도 되는 묶음에 단락이 둘 이상 오면 주제로 나눈 것입니다."""

    cluster: int
    """모델이 본(나누기 전) 묶음의 순번입니다."""
    topic: str
    """모델이 단락마다 씁니다. 안 나눈 묶음에 뿌리 안건이 있으면 코드가 안건 본문으로 바꿉니다."""
    sentences: tuple[SentenceDraft, ...]


@dataclass(frozen=True, slots=True)
class SummaryDrafts:
    headline: ClusterSentenceDraft
    lead: tuple[ClusterSentenceDraft, ...]
    paragraphs: tuple[ParagraphDraft, ...]


@dataclass(frozen=True, slots=True)
class AgendaDraft:
    """안건 하나가 시작하는 자리와 제목입니다.

    자리는 명제를 첫 인용 발화 순으로 늘어놓은 목록의 1 기반 번호입니다(`order_proposals`).
    """

    start: int
    title: str
