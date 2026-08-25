from dataclasses import asdict
from typing import get_type_hints

import pytest

from heymoa.application import dto
from heymoa.application.dto.live_context import (
    CandidateHead,
    ClassificationSnapshot,
    TranscriptSegment,
    validate_snapshot,
)
from heymoa.application.identifiers.tsid import Tsid, new_tsid, parse_tsid, validate_tsid_wire
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    CloseReason,
)


class _Tokenizer:
    def size_of(self, text: str) -> int:
        return len(text)


def _segment(sequence: int) -> TranscriptSegment:
    ids = ("0HZX2K7M9Q4AH", "0K9GVJT2C4Q1Z", "0K9GVJT2C4Q2C")
    return TranscriptSegment(parse_tsid(ids[sequence - 1]), sequence, "확정 전사")


def _candidate(**overrides: object) -> CandidateHead:
    values: dict[str, object] = {
        "candidate_id": parse_tsid("0K9GVJT2C4Q2B"),
        "ordinal": 1,
        "revision": 1,
        "kind": CandidateKind.DECISION,
        "status": CandidateStatus.OPEN,
        "close_reason": None,
        "content": "금요일에 배포한다",
        "created_sequence": 1,
        "last_evidence_sequence": 1,
        "ai_semantic_revision_count": 0,
    }
    values.update(overrides)
    return CandidateHead(**values)  # type: ignore[arg-type]


def _snapshot(**overrides: object) -> ClassificationSnapshot:
    values: dict[str, object] = {
        "snapshot_key": "a" * 64,
        "note_id": parse_tsid("0K9GVJT2C4Q2A"),
        "meeting_ended": False,
        "max_sequence": 2,
        "boundary_sequence": None,
        "from_sequence": 1,
        "to_sequence": 2,
        "context_from_sequence": None,
        "batch": (_segment(1), _segment(2)),
        "before_sequence": (),
        "candidates": (_candidate(),),
    }
    values.update(overrides)
    return ClassificationSnapshot(**values)  # type: ignore[arg-type]


def test_종료된_회의는_경계가_필수다() -> None:
    with pytest.raises(ValueError, match="종료 경계"):
        validate_snapshot(_snapshot(meeting_ended=True, boundary_sequence=None), _Tokenizer())


def test_snapshot_key는_lowercase_sha256이어야_한다() -> None:
    with pytest.raises(ValueError, match="snapshot key") as caught:
        validate_snapshot(_snapshot(snapshot_key="snapshot-1"), _Tokenizer())

    assert type(caught.value).__name__ == "SnapshotValidationError"


def test_batch_sequence는_빠짐없이_연속이어야_한다() -> None:
    with pytest.raises(ValueError, match="연속"):
        validate_snapshot(
            _snapshot(batch=(_segment(1), _segment(3)), to_sequence=3, max_sequence=3),
            _Tokenizer(),
        )


def test_batch는_비어있거나_역전될_수_없다() -> None:
    with pytest.raises(ValueError, match="batch"):
        validate_snapshot(
            _snapshot(from_sequence=2, to_sequence=1, batch=()),
            _Tokenizer(),
        )


def test_이전_전사도_sequence와_text최소값을_검증한다() -> None:
    invalid = TranscriptSegment(parse_tsid("0HZX2K7M9Q4AH"), 0, "")
    with pytest.raises(ValueError, match="이전 전사"):
        validate_snapshot(_snapshot(before_sequence=(invalid,)), _Tokenizer())


def test_부적합한_candidate_head를_조용히_누락하지_않는다() -> None:
    with pytest.raises(ValueError, match="candidate content"):
        validate_snapshot(_snapshot(candidates=(_candidate(content="가" * 501),)), _Tokenizer())


@pytest.mark.parametrize(
    "candidate",
    [
        _candidate(content=""),
        _candidate(ordinal=0),
        _candidate(revision=0),
        _candidate(created_sequence=0),
        _candidate(last_evidence_sequence=0),
        _candidate(ai_semantic_revision_count=-1),
    ],
)
def test_candidate_head의_wire최소값을_검증한다(candidate: CandidateHead) -> None:
    with pytest.raises(ValueError, match="candidate"):
        validate_snapshot(_snapshot(candidates=(candidate,)), _Tokenizer())


def test_snapshot은_공통_tsid_type을_그대로_쓴다() -> None:
    note_id = parse_tsid("0K9GVJT2C4Q2A")
    snapshot = _snapshot(note_id=note_id)
    assert snapshot.note_id is note_id
    assert get_type_hints(ClassificationSnapshot)["note_id"] is Tsid


@pytest.mark.parametrize(
    "value",
    [
        "GK9GVJT2C4Q2A",
        "ZK9GVJT2C4Q2A",
        "0k9gvjt2c4q2a",
        "0K9GVJT2C4Q2I",
        "0K9GVJT2C4Q2L",
        "0K9GVJT2C4Q2O",
        "0K9GVJT2C4Q2U",
        "0K9GVJT2C4Q2",
        "00K9GVJT2C4Q2A",
    ],
)
def test_tsid는_package가_정규화하는_alias도_거부한다(value: str) -> None:
    with pytest.raises(ValueError, match="canonical TSID"):
        parse_tsid(value)


@pytest.mark.parametrize("value", ["0000000000000", "FZZZZZZZZZZZZ"])
def test_tsid는_64bit범위의_양끝_canonical문자열을_허용한다(value: str) -> None:
    assert parse_tsid(value).to_string() == value


@pytest.mark.parametrize("value", [None, 1, True, b"0K9GVJT2C4Q2A"])
def test_tsid_wire는_string이_아니면_parser전에_거부한다(value: object) -> None:
    with pytest.raises(ValueError, match="canonical TSID"):
        validate_tsid_wire(value)


def test_tsid_발급자는_canonical값만_반환한다() -> None:
    for _ in range(100):
        issued = new_tsid()
        assert parse_tsid(issued.to_string()).to_string() == issued.to_string()


def test_frozen_dto는_operation을_wire에_명시적으로_넣는다() -> None:
    candidate = _candidate(status=CandidateStatus.CLOSED, close_reason=CloseReason.RETRACTED)
    assert asdict(candidate)["close_reason"] is CloseReason.RETRACTED


def test_app466이_여섯_delta계약을_public_dto에서_가져온다() -> None:
    assert dto.CreateDelta.operation.value == "CREATE"
    assert dto.AmendDelta.operation.value == "AMEND"
    assert dto.CorrectDelta.operation.value == "CORRECT"
    assert dto.RetractDelta.operation.value == "RETRACT"
    assert dto.ResolveDelta.operation.value == "RESOLVE"
    assert dto.ReaffirmDelta.operation.value == "REAFFIRM"
