import hashlib
from typing import Any

from tsidpy import TSID

from heymoa.application.dto.live_context import (
    CandidateHead,
    ClassificationSnapshot,
    TranscriptSegment,
    validate_snapshot,
)
from heymoa.application.identifiers.tsid import Tsid, parse_tsid
from heymoa.domain.value_objects.live_context import CandidateKind, CandidateStatus, CloseReason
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
) -> ClassificationSnapshot:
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
    snapshot = ClassificationSnapshot(
        string(value, "snapshotKey"),
        eval_tsid("note", meeting_key),
        bool(ended),
        integer(value, "maxSequence"),
        boundary,
        integer(value, "fromSequence"),
        integer(value, "toSequence"),
        before[0].sequence if before else None,
        batch,
        before,
        tuple(_candidate(item, case_id) for item in list_(value, "candidates")),
    )
    try:
        validate_snapshot(snapshot, TiktokenCodec())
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
) -> tuple[TranscriptSegment, ...]:
    segment_keys = string_list(value, key)
    expect(len(set(segment_keys)) == len(segment_keys), f"duplicate {key}")
    loaded: list[TranscriptSegment] = []
    for segment_key in segment_keys:
        record = records.get(segment_key)
        expect(record is not None, f"unknown segmentKey in {key}")
        assert record is not None
        expect(record.corpus_meeting_key == meeting_key, "segment meeting mismatch")
        expect(record.split == split, "segment split mismatch")
        expect(record.meeting_type == meeting_type, "segment meetingType mismatch")
        loaded.append(
            TranscriptSegment(eval_tsid("segment", segment_key), record.sequence, record.text)
        )
    return tuple(loaded)


def _candidate(value: object, case_id: str) -> CandidateHead:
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
    close = item.get("closeReason")
    expect(close is None or isinstance(close, str), "closeReason mismatch")
    try:
        kind = CandidateKind(string(item, "kind"))
        status = CandidateStatus(string(item, "status"))
        close_reason = None if close is None else CloseReason(close)
    except ValueError:
        raise PrivateEvalError("candidate enum mismatch") from None
    return CandidateHead(
        eval_tsid("candidate", f"{case_id}:{string(item, 'candidateKey')}"),
        integer(item, "ordinal"),
        integer(item, "revision"),
        kind,
        status,
        close_reason,
        string(item, "content"),
        integer(item, "createdSequence"),
        integer(item, "lastEvidenceSequence"),
        integer(item, "aiSemanticRevisionCount"),
    )
