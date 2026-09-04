from dataclasses import asdict
from typing import get_type_hints

import pytest

from heymoa.application.dto.live import LiveSnapshot, Proposal, SnapshotValidationError, Utterance
from heymoa.application.identifiers.tsid import Tsid, new_tsid, parse_tsid, validate_tsid_wire
from heymoa.domain.value_objects.change import Operation
from heymoa.domain.value_objects.proposal import ProposalKind


def _utterance(sequence: int, text: str = "확정 전사") -> Utterance:
    ids = ("0HZX2K7M9Q4AH", "0K9GVJT2C4Q1Z", "0K9GVJT2C4Q2C")
    return Utterance(parse_tsid(ids[sequence - 1]), sequence, text, None)


def _proposal(**overrides: object) -> Proposal:
    values: dict[str, object] = {
        "id": parse_tsid("0K9GVJT2C4Q2B"),
        "revision": 1,
        "kind": ProposalKind.DECISION,
        "content": "금요일에 배포한다",
        "closed": False,
        "created_sequence": 1,
        "last_evidence_sequence": 1,
    }
    values.update(overrides)
    return Proposal(**values)  # type: ignore[arg-type]


def _snapshot(**overrides: object) -> LiveSnapshot:
    values: dict[str, object] = {
        "note_id": parse_tsid("0K9GVJT2C4Q2A"),
        "meeting_ended": False,
        "max_sequence": 2,
        "boundary_sequence": None,
        "from_sequence": 1,
        "to_sequence": 2,
        "context_from_sequence": None,
        "window": (),
        "batch": (_utterance(1), _utterance(2)),
        "proposals": (_proposal(),),
    }
    values.update(overrides)
    return LiveSnapshot(**values)  # type: ignore[arg-type]


def test_종료된_회의는_경계가_필수다() -> None:
    with pytest.raises(SnapshotValidationError, match="종료 경계"):
        _snapshot(meeting_ended=True, boundary_sequence=None)


def test_batch_sequence는_빠짐없이_연속이어야_한다() -> None:
    with pytest.raises(SnapshotValidationError, match="연속"):
        _snapshot(batch=(_utterance(1), _utterance(3)), to_sequence=3, max_sequence=3)


def test_batch는_비어있거나_역전될_수_없다() -> None:
    with pytest.raises(SnapshotValidationError, match="batch"):
        _snapshot(from_sequence=2, to_sequence=1, batch=())


def test_앞_맥락도_sequence와_text최소값을_검증한다() -> None:
    invalid = Utterance(parse_tsid("0HZX2K7M9Q4AH"), 0, "", None)
    with pytest.raises(SnapshotValidationError, match="이전 전사"):
        _snapshot(window=(invalid,))


def test_앞_맥락은_배치_앞이어야_한다() -> None:
    with pytest.raises(SnapshotValidationError, match="이전 전사"):
        _snapshot(window=(_utterance(2, "겹치는 발화"),))


@pytest.mark.parametrize(
    "proposal",
    [
        _proposal(revision=0),
        _proposal(created_sequence=0),
        _proposal(last_evidence_sequence=0),
    ],
)
def test_명제의_숫자_필드_최소값을_검증한다(proposal: Proposal) -> None:
    with pytest.raises(SnapshotValidationError, match="명제"):
        _snapshot(proposals=(proposal,))


def test_같은_명제가_두_번_실리면_거절한다() -> None:
    with pytest.raises(SnapshotValidationError, match="유일"):
        _snapshot(proposals=(_proposal(), _proposal(content="다른 내용")))


def test_snapshot은_공통_tsid_type을_그대로_쓴다() -> None:
    note_id = parse_tsid("0K9GVJT2C4Q2A")
    snapshot = _snapshot(note_id=note_id)
    assert snapshot.note_id is note_id
    assert get_type_hints(LiveSnapshot)["note_id"] is Tsid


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
        validate_tsid_wire(value)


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


def test_frozen_dto는_닫힘을_wire에_명시적으로_넣는다() -> None:
    assert asdict(_proposal(closed=True))["closed"] is True


def test_원장_변경_여섯이_domain_어휘에_있다() -> None:
    assert {item.value for item in Operation} == {
        "CREATE",
        "AMEND",
        "CORRECT",
        "RETRACT",
        "RESOLVE",
        "REAFFIRM",
    }


def test_배치_발화의_text가_비면_거절한다() -> None:
    with pytest.raises(SnapshotValidationError, match="확정 전사"):
        _snapshot(batch=(_utterance(1), _utterance(2, "")))


def test_진행_중_회의에_경계가_있으면_거절한다() -> None:
    with pytest.raises(SnapshotValidationError, match="종료 경계"):
        _snapshot(meeting_ended=False, boundary_sequence=2)


def test_종료_경계가_max_sequence를_넘으면_거절한다() -> None:
    with pytest.raises(SnapshotValidationError, match="snapshot 범위"):
        _snapshot(meeting_ended=True, boundary_sequence=3)


def test_batch가_종료_경계를_넘으면_거절한다() -> None:
    with pytest.raises(SnapshotValidationError, match="snapshot 범위"):
        _snapshot(meeting_ended=True, boundary_sequence=1)


def test_from_sequence는_1보다_작을_수_없다() -> None:
    with pytest.raises(SnapshotValidationError, match="batch 범위"):
        _snapshot(from_sequence=0)


def test_배치_하나가_종료_경계에_닿으면_받는다() -> None:
    """`to_sequence == boundary_sequence` 는 마지막 배치의 정상 모양입니다."""
    snapshot = _snapshot(
        meeting_ended=True,
        boundary_sequence=2,
        from_sequence=2,
        batch=(_utterance(2),),
    )

    assert snapshot.batch[-1].sequence == snapshot.boundary_sequence
