import hashlib
from typing import Any

from tsidpy import TSID

from heymoa.application.dto.live import LiveSnapshotDto, ProposalDto, UtteranceDto
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.services.live.proposal_budget import validate_proposals
from heymoa.domain.value_objects.proposals.proposal import ProposalKind, ProposalStatus
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from tests.evaluation.live_context._case_contract.primitives import (
    dict_,
    expect,
    integer,
    is_integer,
    keys,
    list_,
    string,
    string_list,
)
from tests.evaluation.live_context.private_contract import PrivateEvalError, PrivateSegmentRecord


def parse_snapshot(
    value: dict[str, Any],
    case_id: str,
    meeting_key: str,
    split: str,
    meeting_type: str,
    records: dict[str, PrivateSegmentRecord],
) -> LiveSnapshotDto:
    keys(
        value,
        {
            "snapshotKey",
            "meetingEnded",
            "maxSequence",
            "boundarySequence",
            "fromSequence",
            "toSequence",
            "batchSegmentKeys",
            "beforeSegmentKeys",
            "candidates",
        },
        "snapshot",
    )
    batch = _segments(value, "batchSegmentKeys", meeting_key, split, meeting_type, records)
    before = _segments(value, "beforeSegmentKeys", meeting_key, split, meeting_type, records)
    expect(
        not ({item.segment_id for item in batch} & {item.segment_id for item in before}),
        "duplicate snapshot segment",
    )
    boundary = value.get("boundarySequence")
    expect(boundary is None or is_integer(boundary), "boundarySequence must be integer or null")
    ended = value.get("meetingEnded")
    expect(isinstance(ended, bool), "meetingEnded must be boolean")
    string(value, "snapshotKey")
    candidates = sorted(
        (_candidate(item, case_id) for item in list_(value, "candidates")), key=lambda c: c[0]
    )
    expect(
        [ordinal for ordinal, _ in candidates] == list(range(1, len(candidates) + 1)),
        "candidate ordinal must be 1..N",
    )
    try:
        snapshot = LiveSnapshotDto(
            eval_tsid("note", meeting_key),
            bool(ended),
            integer(value, "maxSequence"),
            boundary,
            integer(value, "fromSequence"),
            integer(value, "toSequence"),
            before[0].sequence if before else None,
            before,
            batch,
            tuple(proposal for _, proposal in candidates),
        )
        validate_proposals(snapshot.proposals, TiktokenCodec(), ClassificationPolicy())
    except ValueError as error:
        raise PrivateEvalError(f"snapshot invariant mismatch: {error}") from None
    return snapshot


def eval_tsid(namespace: str, key: str) -> Tsid:
    raw = hashlib.sha256(f"APP-452:{namespace}:{key}".encode()).digest()[:8]
    return parse_tsid(TSID.from_bytes(raw).to_string())


def _segments(
    value: dict[str, Any],
    key: str,
    meeting_key: str,
    split: str,
    meeting_type: str,
    records: dict[str, PrivateSegmentRecord],
) -> tuple[UtteranceDto, ...]:
    segment_keys = string_list(value, key)
    expect(len(set(segment_keys)) == len(segment_keys), f"duplicate {key}")
    loaded: list[UtteranceDto] = []
    for segment_key in segment_keys:
        record = records.get(segment_key)
        expect(record is not None, f"unknown segmentKey in {key}")
        assert record is not None
        expect(record.corpus_meeting_key == meeting_key, "segment meeting mismatch")
        expect(record.split == split, "segment split mismatch")
        expect(record.meeting_type == meeting_type, "segment meetingType mismatch")
        loaded.append(
            UtteranceDto(eval_tsid("segment", segment_key), record.sequence, record.text, None)
        )
    return tuple(loaded)


def _candidate(value: object, case_id: str) -> tuple[int, ProposalDto]:
    """(ordinal, 명제). ordinal 은 채점표가 자리 번호로 쓰므로 순서를 정하는 데만 씁니다."""
    item = dict_(value, "candidate")
    keys(
        item,
        {
            "candidateKey",
            "ordinal",
            "revision",
            "kind",
            "status",
            "closeReason",
            "content",
            "createdSequence",
            "lastEvidenceSequence",
            "aiSemanticRevisionCount",
        },
        "candidate",
    )
    expect(
        item.get("closeReason") is None or isinstance(item["closeReason"], str),
        "closeReason mismatch",
    )
    try:
        kind = ProposalKind(string(item, "kind"))
        status = ProposalStatus(string(item, "status"))
    except ValueError:
        raise PrivateEvalError("candidate enum mismatch") from None
    return (
        integer(item, "ordinal"),
        ProposalDto(
            id=eval_tsid("candidate", f"{case_id}:{string(item, 'candidateKey')}"),
            revision=integer(item, "revision"),
            kind=kind,
            content=string(item, "content"),
            closed=status is ProposalStatus.CLOSED,
            created_sequence=integer(item, "createdSequence"),
            last_evidence_sequence=integer(item, "lastEvidenceSequence"),
        ),
    )
