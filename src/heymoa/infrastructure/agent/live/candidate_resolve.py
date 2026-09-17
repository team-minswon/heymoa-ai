"""Candidate 모델 출력을 application 단위로 옮겨 원장 변경을 확정합니다."""

from typing import Protocol

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.dto.live import (
    CandidateReason,
    CandidateVerdict,
    ClassificationResult,
    DraftQualifier,
    DraftUnit,
    Dropped,
    ModelInput,
    SemanticTransition,
)
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.services.live.candidate_changes import compile_candidate_changes
from heymoa.domain.value_objects.change import CitationRole, DropReason, Operation
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.live.model_io.candidate_output import (
    Draft,
    DroppedCandidateItem,
    ParsedCandidateOutput,
    Transition,
)

__all__ = ["resolve_candidate_output"]


class _Versions(Protocol):
    @property
    def model_version(self) -> str: ...
    @property
    def prompt_version(self) -> str: ...
    @property
    def tokenizer_version(self) -> str: ...
    @property
    def shortlist_version(self) -> str: ...


def resolve_candidate_output(
    parsed: ParsedCandidateOutput,
    model_input: ModelInput,
    versions: _Versions,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> ClassificationResult:
    drafts = tuple(_draft(item) for item in parsed.drafts)
    transitions = tuple(
        (_transition(item), item.model_dump(mode="json")) for item in parsed.transitions
    )
    compiled = compile_candidate_changes(model_input, drafts, transitions, tokenizer, policy)
    malformed = tuple(_dropped(item, position) for position, item in enumerate(parsed.dropped, 1))
    drops = _within_limit((*compiled.drops, *malformed), len(compiled.changes), policy.max_deltas)
    raw_count = len(parsed.transitions) + len(parsed.dropped)
    return ClassificationResult(
        model_input=model_input,
        changes=compiled.changes,
        drops=drops,
        raw_delta_count=raw_count,
        semantic_unit_count=compiled.semantic_units,
        raw_delta_saturated=raw_count >= policy.max_deltas,
        semantic_unit_saturated=compiled.semantic_units == policy.max_deltas
        or compiled.unit_limit_drop,
        model_version=versions.model_version,
        prompt_version=versions.prompt_version,
        tokenizer_version=versions.tokenizer_version,
        shortlist_version=versions.shortlist_version,
    )


def _draft(item: Draft) -> DraftUnit:
    qualifier = item.qualifier
    return DraftUnit(
        ordinal=item.ordinal,
        cluster=item.cluster,
        verdict=CandidateVerdict(item.verdict),
        reason=CandidateReason(item.reason) if item.reason is not None else None,
        kind=ProposalKind(item.kind) if item.kind is not None else None,
        content=item.content,
        qualifier=DraftQualifier(
            qualifier.subject,
            qualifier.action_or_state,
            qualifier.target,
            qualifier.modality,
            qualifier.condition,
            qualifier.time,
            qualifier.scope,
        ),
        evidence=tuple((entry.line, CitationRole(entry.role)) for entry in item.evidence),
        references=tuple(item.references),
    )


def _transition(item: Transition) -> SemanticTransition:
    return SemanticTransition(
        group=item.group,
        result=item.result,
        drafts=tuple(item.drafts),
        operation=Operation(item.operation),
        target=item.target,
        expected_target_revision=item.expected_target_revision,
    )


def _dropped(item: DroppedCandidateItem, fallback: int) -> Dropped:
    raw = item.raw
    ordinal = _integer(raw, "result") or _integer(raw, "ordinal") or fallback
    return Dropped(ordinal, DropReason.SCHEMA_INVALID, raw, _integer(raw, "target"))


def _integer(raw: JsonValue, field: str) -> int | None:
    if not isinstance(raw, dict):
        return None
    value = raw.get(field)
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _within_limit(drops: tuple[Dropped, ...], changes: int, maximum: int) -> tuple[Dropped, ...]:
    return drops[: max(0, maximum - changes)]
