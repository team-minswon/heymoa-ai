"""요약 초안을 입력의 참조로 해석하고 검증합니다. 문장 하나가 틀리면 영역 실패입니다.

관계 선별(`screen_relations`)은 관계 하나 단위로 버리지만, 요약은 부분 문장을 성공으로 싣지 않습니다
— 빠진 문장이 있는 요약은 읽는 사람이 알 수 없는 누락입니다. 표 밖 라벨, 클러스터 밖 참조, 없는 관계
번호, 참조 없는 문장, 클러스터를 안 가리키는 헤드라인·리드는 모두 `ValueError`(INVALID_OUTPUT) 입니다.
불변식의 대부분은 결과 값이 만들 때 검사하므로 여기서는 해석과 짝 맞추기만 합니다.

큰 묶음은 모델이 단락 둘 이상으로 나눕니다. 어느 명제가 어느 단락에 드는지는 모델이 따로 선언하지 않고
문장의 인용에서 코드가 도출합니다 — 선언이 둘이면 어긋난 쪽이 영역을 죽입니다(실측에서 같은 결정을 두
주제에 넣어 실패). 인용되지 않은 구성원은 관계로 이어진 구성원 곁, 그것도 없으면 발화 순으로 가장 가까운
구성원 곁에 붙입니다. 나눈 단락마다 클러스터가 되고 순번은 다시 매기며, 헤드라인·리드가 가리킨 옛 순번은
나눈 묶음 전부로 옮깁니다.

나눈 단락이 나누기 규칙(도출·소속·나눠도 되는 묶음)에 걸리면 요약을 버리지 않고 그 묶음만 안 나눈 단락
하나로 합칩니다. 모델 문장은 쓴 순서대로 전부 싣고, 합친 단락도 위의 참조 검사를 그대로 받습니다. 문장
상한은 모델이 쓴 단락마다의 상한이라 합친 단락은 그 수를 넘을 수 있습니다(server 는 문장 수를 보지 않습니다).
"""

from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass

from heymoa.application.dto.meeting_analysis.input import ProposalReference
from heymoa.application.dto.meeting_analysis.summary import (
    ClusterSentence,
    ClusterSentenceDraft,
    ClusterSet,
    MeetingCluster,
    ParagraphDraft,
    RelationKey,
    SentenceDraft,
    SummaryDrafts,
    SummaryInput,
    SummaryParagraph,
    SummaryResult,
    SummarySentence,
)
from heymoa.application.services.meeting_clusters import ClusterItems, split_cluster
from heymoa.application.services.meeting_references import resolve_label
from heymoa.application.services.meeting_skeleton import build_skeleton

__all__ = ["SummaryScreening", "screen_summary"]

type _Child = tuple[MeetingCluster, str | None, tuple[SentenceDraft, ...]]
"""단락 하나가 될 묶음, 모델 주제(안건이 있으면 None), 그 단락의 문장입니다."""


@dataclass(frozen=True, slots=True)
class SummaryScreening:
    result: SummaryResult
    merged: Mapping[int, ValueError]
    """나누기 규칙에 걸려 합친 묶음입니다. 모델이 본 순번 → 걸린 규칙."""


def screen_summary(inputs: SummaryInput, drafts: SummaryDrafts) -> SummaryScreening:
    clusters = {cluster.ordinal: cluster for cluster in inputs.clustering.clusters}
    by_cluster: dict[int, list[ParagraphDraft]] = defaultdict(list)
    for paragraph in drafts.paragraphs:
        by_cluster[paragraph.cluster].append(paragraph)
    if set(by_cluster) != set(clusters):
        raise ValueError("단락은 클러스터마다 하나 이상이어야 하고 순번이 짝이 맞아야 합니다")

    # 순번을 다시 매깁니다. 나눈 묶음은 그 자리에서 여러 묶음이 됩니다.
    rebuilt: list[MeetingCluster] = []
    renumbered: dict[int, tuple[int, ...]] = {}
    paragraphs: list[SummaryParagraph] = []
    merged: dict[int, ValueError] = {}
    for ordinal in sorted(clusters):
        cluster, items = clusters[ordinal], by_cluster[ordinal]
        children: tuple[_Child, ...] | None = None
        if len(items) > 1:
            try:
                children = _split(inputs, cluster, items, len(rebuilt) + 1)
            except ValueError as error:
                merged[ordinal] = error
        if children is None:
            children = (_whole(cluster, items, len(rebuilt) + 1),)
        renumbered[ordinal] = tuple(child.ordinal for child, _, _ in children)
        for child, topic, sentences in children:
            rebuilt.append(child)
            paragraphs.append(_paragraph(inputs, child, topic, sentences, cluster))
    result = SummaryResult(
        ClusterSet(tuple(rebuilt)),
        _sentence(drafts.headline, renumbered),
        tuple(_sentence(item, renumbered) for item in drafts.lead),
        tuple(paragraphs),
    )
    return SummaryScreening(result, merged)


def _whole(cluster: MeetingCluster, items: list[ParagraphDraft], ordinal: int) -> _Child:
    """안 나눈 단락 하나입니다. 뿌리 안건이 있으면 주제는 안건 본문이고, 없으면 모델이 쓴 주제를 잇습니다."""
    topic = (
        None
        if cluster.agenda is not None
        else " · ".join(item.topic for item in items if item.topic.strip())
    )
    sentences = tuple(sentence for item in items for sentence in item.sentences)
    return _renumbered(cluster, ordinal), topic, sentences


def _split(
    inputs: SummaryInput, cluster: MeetingCluster, items: list[ParagraphDraft], first: int
) -> tuple[_Child, ...]:
    if cluster.ordinal not in inputs.splittable:
        raise ValueError("나눠도 되지 않는 묶음을 나눴습니다")
    groups = _groups(inputs, cluster, items)
    return tuple(
        (child, draft.topic, _within(inputs, child, draft.sentences))
        for child, draft in zip(split_cluster(inputs, cluster, groups, first), items, strict=True)
    )


def _renumbered(cluster: MeetingCluster, ordinal: int) -> MeetingCluster:
    return MeetingCluster(
        ordinal,
        cluster.agenda,
        cluster.members,
        cluster.relations,
        cluster.also,
        cluster.signals,
        cluster.center,
    )


def _groups(
    inputs: SummaryInput, cluster: MeetingCluster, items: list[ParagraphDraft]
) -> tuple[tuple[ProposalReference, ...], ...]:
    """단락의 인용에서 구성원 배치를 도출합니다. 먼저 인용한 단락이 소속이고 안건은 뿌리라 세지 않습니다."""
    meeting = inputs.meeting
    placed: dict[ProposalReference, int] = {}
    for index, item in enumerate(items):
        for sentence in item.sentences:
            for label in sentence.proposals:
                placed.setdefault(resolve_label(meeting, label), index)
    members = [m.proposal for m in cluster.members]
    placed = {ref: index for ref, index in placed.items() if ref in members}
    if len(set(placed.values())) != len(items):
        raise ValueError("나눈 단락마다 이 묶음의 명제를 하나 이상 말해야 합니다")

    lookup = ClusterItems(meeting)
    neighbors: dict[ProposalReference, list[ProposalReference]] = defaultdict(list)
    for key in cluster.relations:
        neighbors[key.source].append(key.target)
        neighbors[key.target].append(key.source)
    for member in members:
        if member in placed:
            continue
        beside = next((n for n in neighbors[member] if n in placed), None)
        if beside is None:
            beside = min(
                placed,
                key=lambda ref: abs(lookup.first_sequence(ref) - lookup.first_sequence(member)),
            )
        placed[member] = placed[beside]
    return tuple(
        tuple(member for member in members if placed[member] == index)
        for index in range(len(items))
    )


def _within(
    inputs: SummaryInput, child: MeetingCluster, sentences: tuple[SentenceDraft, ...]
) -> tuple[SentenceDraft, ...]:
    """다른 단락에 소속된 명제의 인용을 문장에서 뺍니다. 인용이 하나도 안 남는 문장은 거절합니다."""
    kept: list[SentenceDraft] = []
    for sentence in sentences:
        labels = tuple(
            label
            for label in sentence.proposals
            if resolve_label(inputs.meeting, label) in child.references
        )
        if not labels:
            raise ValueError("문장이 말하는 명제가 전부 다른 단락에 들었습니다")
        kept.append(SentenceDraft(sentence.text, labels, sentence.relations))
    return tuple(kept)


def _sentence(
    draft: ClusterSentenceDraft, renumbered: dict[int, tuple[int, ...]]
) -> ClusterSentence:
    if not set(draft.clusters) <= set(renumbered):
        raise ValueError("헤드라인·리드가 없는 클러스터를 가리킵니다")
    clusters = tuple(dict.fromkeys(new for old in draft.clusters for new in renumbered[old]))
    return ClusterSentence(draft.text, clusters)


def _paragraph(
    inputs: SummaryInput,
    cluster: MeetingCluster,
    topic: str | None,
    sentences: tuple[SentenceDraft, ...],
    numbered: MeetingCluster,
) -> SummaryParagraph:
    """단락 하나를 해석합니다. 관계 번호는 모델이 본 표(나누기 전 묶음)의 번호입니다."""
    meeting = inputs.meeting
    if topic is not None and topic.strip():
        heading = topic
    elif cluster.agenda is not None:
        heading = next(
            item.content for item in meeting.proposals if item.reference == cluster.agenda
        )
    else:
        raise ValueError("뿌리 없는 클러스터의 단락에는 모델이 쓴 주제가 필요합니다")
    skeleton = build_skeleton(meeting, cluster)
    inside = set(cluster.relations)
    resolved = tuple(
        SummarySentence(
            sentence.text,
            tuple(resolve_label(meeting, label) for label in sentence.proposals),
            tuple(
                key
                for key in (_relation(numbered, number) for number in sentence.relations)
                if key in inside
            ),
        )
        for sentence in sentences
    )
    return SummaryParagraph(cluster.ordinal, heading, skeleton.slots, resolved, skeleton.open)


def _relation(cluster: MeetingCluster, number: int) -> RelationKey:
    if not 1 <= number <= len(cluster.relations):
        raise ValueError("클러스터 표에 없는 관계 번호입니다")
    return cluster.relations[number - 1]
