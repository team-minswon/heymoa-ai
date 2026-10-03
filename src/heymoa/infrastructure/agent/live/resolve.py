"""모델 출력을 명제로 읽고, 모델이 본 것과 비교해 변경으로 확정합니다."""

from dataclasses import dataclass
from typing import Protocol

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.dto.live import (
    ChangeDto,
    CitedLineDto,
    ClassificationResultDto,
    DroppedDto,
    ModelInputDto,
    ProposalOutputDto,
)
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.services.live.derive_changes import derive_changes
from heymoa.domain.value_objects.change import CitationRole, DropReason
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.agent.live.model_io.output import CreateOutput, Parsed, UpdateOutput

__all__ = ["resolve_output"]


class _Versions(Protocol):
    @property
    def model_version(self) -> str: ...
    @property
    def prompt_version(self) -> str: ...
    @property
    def tokenizer_version(self) -> str: ...
    @property
    def shortlist_version(self) -> str: ...


@dataclass(frozen=True, slots=True)
class _Read:
    outputs: tuple[tuple[ProposalOutputDto, JsonValue], ...]
    malformed: tuple[DroppedDto, ...]


def resolve_output(
    parsed: Parsed,
    model_input: ModelInputDto,
    versions: _Versions,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> ClassificationResultDto:
    read = _read_outputs(parsed)
    derived = derive_changes(model_input, read.outputs, tokenizer, policy)
    drops = _within_delta_limit(derived.changes, (*derived.drops, *read.malformed), policy)
    raw_count = len(read.outputs) + len(read.malformed)
    return ClassificationResultDto(
        model_input=model_input,
        changes=derived.changes,
        drops=drops,
        raw_delta_count=raw_count,
        semantic_unit_count=derived.semantic_units,
        raw_delta_saturated=raw_count >= policy.max_deltas,
        semantic_unit_saturated=(
            derived.semantic_units == policy.max_deltas or derived.unit_limit_drop
        ),
        model_version=versions.model_version,
        prompt_version=versions.prompt_version,
        tokenizer_version=versions.tokenizer_version,
        shortlist_version=versions.shortlist_version,
        analysis=parsed.analysis,
        trimmed_references=derived.trimmed_references,
    )


def _within_delta_limit(
    changes: tuple[ChangeDto, ...], drops: tuple[DroppedDto, ...], policy: ClassificationPolicy
) -> tuple[DroppedDto, ...]:
    """서버는 `deltas + drops` 합계를 7 로 제한합니다 (`ApplyLimits.MAX_DELTAS`). 변경은 이미
    의미 단위 예산 안이므로 넘치는 것은 drop 뿐이고, 앞에서부터 남깁니다. 잘린 drop 은 서버
    기록에서 빠질 뿐 변경은 잃지 않습니다 — 넘겨 보내면 서버가 전체를 거절해 변경까지 잃습니다."""
    room = max(0, policy.max_deltas - len(changes))
    return drops[:room]


def _read_outputs(parsed: Parsed) -> _Read:
    """출력 문법(creates·updates·mode)을 명제로 읽습니다. 문법이 명제가 되면 이 함수가 사라집니다."""
    outputs = [
        *((_from_create(item), item.model_dump()) for item in parsed.creates),
        *((_from_update(item), item.model_dump()) for item in parsed.updates),
    ]
    malformed = tuple(
        DroppedDto(len(outputs) + position, DropReason.SCHEMA_INVALID, item.raw, item.target)
        for position, item in enumerate(parsed.dropped)
    )
    return _Read(tuple(outputs), malformed)


def _from_create(item: CreateOutput) -> ProposalOutputDto:
    return ProposalOutputDto(
        existing=None,
        kind=ProposalKind(item.kind),
        content=item.content,
        closed=False,
        answers=item.answers,
        citations=_cited_lines(item),
        references=tuple(entry.line for entry in item.references),
    )


def _from_update(item: UpdateOutput) -> ProposalOutputDto:
    return ProposalOutputDto(
        existing=item.target,
        kind=None,
        content=item.content if item.mode == "REPLACE" else None,
        closed=item.mode == "CLOSE",
        answers=None,
        citations=_cited_lines(item),
        references=tuple(entry.line for entry in item.references),
    )


def _cited_lines(item: CreateOutput | UpdateOutput) -> tuple[CitedLineDto, ...]:
    return tuple(CitedLineDto(entry.line, CitationRole(entry.role)) for entry in item.evidence)
