"""S1 단일 호출의 군집·적격성·draft·transition 출력 계약입니다."""

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated, Literal
from unicodedata import normalize

from pydantic import (
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    JsonValue,
    StrictInt,
    StrictStr,
    TypeAdapter,
    ValidationError,
    model_validator,
)

from heymoa.domain.value_objects.change import MAX_CITATIONS
from heymoa.infrastructure.agent.live.model_io.candidate_output_schema import (
    build_candidate_output_schema,
)

STRICT = ConfigDict(extra="forbid", strict=True)
type PropositionKind = Literal["DECISION", "ACTION_ITEM", "ISSUE", "STATUS_REPORT", "INSIGHT"]
type CandidateReason = Literal[
    "NOISE",
    "MEETING_META",
    "DUPLICATE",
    "EXAMPLE",
    "HYPOTHETICAL",
    "UNADOPTED_PROPOSAL",
    "QUOTED_EXTERNAL",
    "JOKE_OR_IRONY",
    "INFORMATION_REQUEST",
    "UNSUPPORTED",
    "AMBIGUOUS_SUBJECT",
    "AMBIGUOUS_TARGET",
    "AMBIGUOUS_ACCEPTANCE",
    "AMBIGUOUS_BOUNDARY",
    "INSUFFICIENT_EVIDENCE",
]

_REJECT_REASONS = frozenset(
    {
        "NOISE",
        "MEETING_META",
        "DUPLICATE",
        "EXAMPLE",
        "HYPOTHETICAL",
        "UNADOPTED_PROPOSAL",
        "QUOTED_EXTERNAL",
        "JOKE_OR_IRONY",
        "INFORMATION_REQUEST",
        "UNSUPPORTED",
    }
)
_ABSTAIN_REASONS = frozenset(
    {
        "AMBIGUOUS_SUBJECT",
        "AMBIGUOUS_TARGET",
        "AMBIGUOUS_ACCEPTANCE",
        "AMBIGUOUS_BOUNDARY",
        "INSUFFICIENT_EVIDENCE",
    }
)

__all__ = [
    "ParsedCandidateOutput",
    "RawCandidateOutput",
    "build_candidate_output_schema",
    "parse_candidate_output",
]


def _normalized(value: object) -> object:
    return normalize("NFC", value) if isinstance(value, str) else value


type Content = Annotated[
    StrictStr, BeforeValidator(_normalized), Field(min_length=1, max_length=500)
]


class Cluster(BaseModel):
    model_config = STRICT

    ordinal: StrictInt
    batch_lines: list[StrictInt] = Field(min_length=1)
    window_lines: list[StrictInt]
    role: Literal["NOISE", "CONTEXT_ONLY", "PROPOSITION_CANDIDATE", "UNRESOLVED"]


class Qualifier(BaseModel):
    model_config = STRICT

    subject: Content | None
    action_or_state: Content | None
    target: Content | None
    modality: Content | None
    condition: Content | None
    time: Content | None
    scope: Content | None


class Evidence(BaseModel):
    model_config = STRICT

    line: StrictInt
    role: Literal["SUPPORTS", "REFUTES", "CONDITIONS", "RETRACTS"]


class Draft(BaseModel):
    model_config = STRICT

    ordinal: StrictInt
    cluster: StrictInt
    verdict: Literal["ACCEPT", "ABSTAIN", "REJECT"]
    reason: CandidateReason | None
    kind: PropositionKind | None
    content: Content | None
    qualifier: Qualifier
    evidence: list[Evidence] = Field(max_length=MAX_CITATIONS)
    references: list[StrictInt] = Field(max_length=MAX_CITATIONS)

    @model_validator(mode="after")
    def _validate_verdict(self) -> "Draft":
        if self.verdict == "ACCEPT":
            if self.kind is None or self.content is None or not self.evidence:
                raise ValueError("ACCEPT에는 kind, content, 직접 근거가 있어야 합니다")
            if self.reason is not None:
                raise ValueError("ACCEPT에는 제외·보류 사유를 쓰지 않습니다")
            if self.kind == "ACTION_ITEM" and not all(
                (self.qualifier.subject, self.qualifier.action_or_state, self.qualifier.target)
            ):
                raise ValueError("ACTION_ITEM에는 담당 주체·행동·대상이 있어야 합니다")
            return self
        if self.reason is None:
            raise ValueError(f"{self.verdict}에는 사유가 있어야 합니다")
        allowed = _ABSTAIN_REASONS if self.verdict == "ABSTAIN" else _REJECT_REASONS
        if self.reason not in allowed:
            raise ValueError(f"{self.verdict} 사유가 판정과 다릅니다")
        if self.kind is not None or self.content is not None:
            raise ValueError(f"{self.verdict}는 명제를 만들지 않습니다")
        return self


class Transition(BaseModel):
    model_config = STRICT

    group: StrictInt
    result: StrictInt
    drafts: list[StrictInt] = Field(min_length=1)
    operation: Literal["CREATE", "AMEND", "CORRECT", "RETRACT", "RESOLVE", "REAFFIRM"]
    target: StrictInt | None
    expected_target_revision: StrictInt | None

    @model_validator(mode="after")
    def _validate_target(self) -> "Transition":
        if self.operation == "CREATE":
            if self.target is not None or self.expected_target_revision is not None:
                raise ValueError("CREATE에는 기존 target이 없습니다")
            return self
        if self.target is None or self.expected_target_revision is None:
            raise ValueError(f"{self.operation}에는 target과 revision이 있어야 합니다")
        return self


class RawCandidateOutput(BaseModel):
    """봉투만 검증하고 항목 오류는 독립적으로 격리합니다."""

    model_config = STRICT

    clusters: list[JsonValue] = Field(max_length=7)
    drafts: list[JsonValue] = Field(max_length=7)
    transitions: list[JsonValue] = Field(max_length=7)


@dataclass(frozen=True, slots=True)
class DroppedCandidateItem:
    section: Literal["clusters", "drafts", "transitions"]
    raw: JsonValue


@dataclass(frozen=True, slots=True)
class ParsedCandidateOutput:
    clusters: tuple[Cluster, ...]
    drafts: tuple[Draft, ...]
    transitions: tuple[Transition, ...]
    dropped: tuple[DroppedCandidateItem, ...]


_CLUSTER_ADAPTER = TypeAdapter(Cluster)
_DRAFT_ADAPTER = TypeAdapter(Draft)
_TRANSITION_ADAPTER = TypeAdapter(Transition)


def _parse_items[T](
    section: Literal["clusters", "drafts", "transitions"],
    adapter: TypeAdapter[T],
    items: list[JsonValue],
) -> tuple[list[T], list[DroppedCandidateItem]]:
    kept: list[T] = []
    dropped: list[DroppedCandidateItem] = []
    for item in items:
        try:
            kept.append(adapter.validate_python(item))
        except ValidationError:
            dropped.append(DroppedCandidateItem(section, item))
    return kept, dropped


def parse_candidate_output(raw: RawCandidateOutput) -> ParsedCandidateOutput:
    clusters, cluster_drops = _parse_items("clusters", _CLUSTER_ADAPTER, raw.clusters)
    drafts, draft_drops = _parse_items("drafts", _DRAFT_ADAPTER, raw.drafts)
    transitions, transition_drops = _parse_items(
        "transitions", _TRANSITION_ADAPTER, raw.transitions
    )
    invalid_groups, reject_all_transitions = _invalid_transition_groups(transition_drops)
    clusters, drafts, transitions, linked_drops = _validate_links(
        clusters,
        drafts,
        transitions,
        invalid_groups,
        reject_all_transitions,
    )
    return ParsedCandidateOutput(
        tuple(clusters),
        tuple(drafts),
        tuple(transitions),
        (*cluster_drops, *draft_drops, *transition_drops, *linked_drops),
    )


def _validate_links(
    clusters: list[Cluster],
    drafts: list[Draft],
    transitions: list[Transition],
    invalid_groups: set[int],
    reject_all_transitions: bool,
) -> tuple[list[Cluster], list[Draft], list[Transition], list[DroppedCandidateItem]]:
    drops: list[DroppedCandidateItem] = []
    clusters = _unique_items("clusters", clusters, lambda item: item.ordinal, drops)
    cluster_by_ordinal = {item.ordinal: item for item in clusters}
    drafts = _unique_items("drafts", drafts, lambda item: item.ordinal, drops)
    linked_drafts: list[Draft] = []
    for draft in drafts:
        cluster = cluster_by_ordinal.get(draft.cluster)
        if cluster is None or not _draft_matches_cluster(draft, cluster):
            drops.append(DroppedCandidateItem("drafts", draft.model_dump(mode="json")))
            continue
        linked_drafts.append(draft)

    accepted = {item.ordinal for item in linked_drafts if item.verdict == "ACCEPT"}
    invalid_groups.update(
        {
            item.group
            for item in transitions
            if item.result not in item.drafts or not set(item.drafts) <= accepted
        }
    )
    if reject_all_transitions:
        invalid_groups.update(item.group for item in transitions)
    group_results = Counter((item.group, item.result) for item in transitions)
    invalid_groups.update(group for (group, _), count in group_results.items() if count > 1)
    kept_transitions: list[Transition] = []
    for transition in transitions:
        if transition.group in invalid_groups:
            drops.append(DroppedCandidateItem("transitions", transition.model_dump(mode="json")))
            continue
        kept_transitions.append(transition)
    return clusters, linked_drafts, kept_transitions, drops


def _draft_matches_cluster(draft: Draft, cluster: Cluster) -> bool:
    if draft.verdict == "ACCEPT" and cluster.role != "PROPOSITION_CANDIDATE":
        return False
    evidence = {item.line for item in draft.evidence}
    if not evidence <= set(cluster.batch_lines):
        return False
    return set(draft.references) <= set(cluster.window_lines)


def _invalid_transition_groups(
    drops: list[DroppedCandidateItem],
) -> tuple[set[int], bool]:
    groups: set[int] = set()
    for drop in drops:
        raw = drop.raw
        if not isinstance(raw, dict):
            return groups, True
        group = raw.get("group")
        if not isinstance(group, int) or isinstance(group, bool):
            return groups, True
        groups.add(group)
    return groups, False


def _unique_items[T: BaseModel](
    section: Literal["clusters", "drafts"],
    items: list[T],
    key: Callable[[T], int],
    drops: list[DroppedCandidateItem],
) -> list[T]:
    repeated = {value for value, count in Counter(map(key, items)).items() if count > 1}
    kept: list[T] = []
    for item in items:
        if key(item) in repeated:
            drops.append(DroppedCandidateItem(section, item.model_dump(mode="json")))
            continue
        kept.append(item)
    return kept
