from collections.abc import Mapping, Sequence
from unicodedata import normalize

from heymoa.application.dto.live_context import (
    CandidateHead,
    RenderedLine,
    ResolvedEvidence,
)
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.domain.value_objects.live_context import (
    CandidateStatus,
    DropReason,
    EvidenceRole,
    LineSource,
)
from heymoa.infrastructure.agent.live.contract.wire import Evidence as ModelEvidence


class InvalidDeltaError(Exception):
    def __init__(self, reason: DropReason) -> None:
        self.reason = reason


def resolve_target(
    ordinal: int,
    expected_revision: int,
    heads: Mapping[int, CandidateHead],
) -> CandidateHead:
    head = heads.get(ordinal)
    if head is None:
        raise InvalidDeltaError(DropReason.UNKNOWN_ORDINAL)
    if head.status is CandidateStatus.CLOSED:
        raise InvalidDeltaError(DropReason.CLOSED_TARGET)
    if expected_revision != head.revision:
        raise InvalidDeltaError(DropReason.INVALID_TARGET_REVISION)
    return head


def resolve_provenance(
    evidence: Sequence[ModelEvidence],
    context_anchors: Sequence[int],
    lines: Mapping[int, RenderedLine],
) -> tuple[tuple[ResolvedEvidence, ...], tuple[RenderedLine, ...]]:
    resolved_evidence: list[ResolvedEvidence] = []
    for item in evidence:
        line = _line(lines, item.line)
        # **role 은 보지 않습니다.** 줄이 BATCH 인지만 봅니다.
        #
        # 한때 `REFERENCES` 만 WINDOW 를 가리킬 수 있게 두었습니다. 그때는 모델이 WINDOW
        # 줄번호를 볼 수 있었기 때문입니다. 지금은 WINDOW 에 번호가 없어(`render.py`)
        # 모델이 가리킬 방법이 없고, 그 예외는 role 이 유효성을 가르는 자리만 남깁니다 —
        # 라벨이 노드를 죽이는 그 구조입니다.
        if line.source is not LineSource.BATCH:
            raise InvalidDeltaError(DropReason.INVALID_LINE_SOURCE)
        resolved_evidence.append(ResolvedEvidence(EvidenceRole(item.role), line))
    anchors = tuple(_line(lines, number) for number in context_anchors)
    if any(line.source is not LineSource.WINDOW for line in anchors):
        raise InvalidDeltaError(DropReason.INVALID_LINE_SOURCE)
    return tuple(resolved_evidence), anchors


def validate_content(
    value: str,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> str:
    content = normalize("NFC", value)
    if (
        not content
        or len(content) > policy.max_candidate_codepoints
        or tokenizer.size_of(content) > policy.max_candidate_tokens
    ):
        raise InvalidDeltaError(DropReason.OPERATION_INVARIANT)
    return content


def validate_changed_content(
    value: str,
    head: CandidateHead,
    tokenizer: TokenCodec,
    policy: ClassificationPolicy,
) -> str:
    content = validate_content(value, tokenizer, policy)
    if content == normalize("NFC", head.content):
        raise InvalidDeltaError(DropReason.OPERATION_INVARIANT)
    return content


def _line(lines: Mapping[int, RenderedLine], number: int) -> RenderedLine:
    line = lines.get(number)
    if line is None:
        raise InvalidDeltaError(DropReason.UNKNOWN_LINE)
    return line
