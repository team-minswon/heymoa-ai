"""주기 기록이 모델이 본 것을 번호 표 그대로, 본문 없이, 버전을 달고 옮기는지 봅니다."""

import json

from tsidpy import TSID

from heymoa.application.dto.live import (
    Change,
    ClassificationResult,
    Dropped,
    ModelInput,
    Proposal,
    ShortlistedProposal,
    Utterance,
)
from heymoa.application.dto.live.cycle_record import CycleRecord
from heymoa.application.services.live.cycle_record import record_cycle, record_failure
from heymoa.domain.value_objects.change import DropReason, Operation
from heymoa.domain.value_objects.proposal import ProposalKind, SelectionChannel

KEYS = {
    "schema_version",
    "window",
    "batch",
    "proposals",
    "unindexed",
    "over_budget",
    "changes",
    "drops",
    "produced_by",
}


def _utterance(sequence: int) -> Utterance:
    return Utterance(TSID(sequence), sequence, f"발화 본문 {sequence}", None)


def _proposal(number: int) -> Proposal:
    return Proposal(
        TSID(100 + number), 2, ProposalKind.DECISION, f"명제 내용 {number}", False, 1, 1
    )


def _result() -> ClassificationResult:
    first, second = _proposal(1), _proposal(2)
    shown = ModelInput(
        window=(_utterance(1),),
        batch=(_utterance(2), _utterance(3)),
        proposals=(
            ShortlistedProposal(first, SelectionChannel.SURFACE, ()),
            ShortlistedProposal(second, SelectionChannel.SEMANTIC, (_utterance(1),)),
        ),
        unindexed=1,
        over_budget=3,
    )
    return ClassificationResult(
        model_input=shown,
        changes=(
            Change(0, Operation.CREATE, None, ProposalKind.ACTION_ITEM, "새 내용", ()),
            Change(1, Operation.AMEND, second, None, "고친 내용", ()),
        ),
        drops=(Dropped(2, DropReason.UNKNOWN_LINE, {"raw": "본문"}, 1),),
        raw_delta_count=3,
        semantic_unit_count=2,
        raw_delta_saturated=False,
        semantic_unit_saturated=False,
        model_version="model-v1",
        prompt_version="prompt-v1",
        tokenizer_version="tok-v1",
        shortlist_version="shortlist-v1",
    )


def _dumped() -> dict[str, object]:
    return record_cycle(_result()).model_dump(mode="json")


def test_키_집합이_번호_표와_같다() -> None:
    assert set(_dumped()) == KEYS


def test_모양_버전은_1이다() -> None:
    assert _dumped()["schema_version"] == 1


def test_앞_맥락과_배치는_줄_순서대로_세그먼트_id다() -> None:
    dumped = _dumped()

    assert (dumped["window"], dumped["batch"]) == ([str(TSID(1))], [str(TSID(2)), str(TSID(3))])


def test_선별_명제는_슬롯_순서로_id와_축을_든다() -> None:
    assert _dumped()["proposals"] == [
        {"id": str(TSID(101)), "revision": 2, "channel": "SURFACE", "said": []},
        {"id": str(TSID(102)), "revision": 2, "channel": "SEMANTIC", "said": [str(TSID(1))]},
    ]


def test_변경의_대상은_슬롯_번호로_적힌다() -> None:
    assert _dumped()["changes"] == [
        {"output_ordinal": 0, "operation": "CREATE", "target_slot": None, "kind": "ACTION_ITEM"},
        {"output_ordinal": 1, "operation": "AMEND", "target_slot": 2, "kind": None},
    ]


def test_탈락은_사유와_겨냥한_슬롯만_남긴다() -> None:
    assert _dumped()["drops"] == [{"output_ordinal": 2, "reason": "UNKNOWN_LINE", "target_slot": 1}]


def test_만든_것의_버전은_produced_by에_있다() -> None:
    assert _dumped()["produced_by"] == {
        "model": "model-v1",
        "prompt": "prompt-v1",
        "shortlist": "shortlist-v1",
    }


def test_본문은_어디에도_없다() -> None:
    """정본은 서버에 있습니다. 원장에서 본문을 읽기 시작하면 정본이 두 벌이 됩니다."""
    dumped = json.dumps(_dumped(), ensure_ascii=False)

    assert all(
        word not in dumped for word in ("발화 본문", "명제 내용", "새 내용", "고친 내용", "본문")
    )


def test_쓴_것을_같은_모양으로_되읽는다() -> None:
    """읽는 쪽(스크립트)이 쓰는 쪽과 같은 스키마를 씁니다."""
    record = record_cycle(_result())

    assert CycleRecord.model_validate(record.model_dump(mode="json")) == record


def test_실패_기록은_버전과_오류_종류뿐이다() -> None:
    assert record_failure(ValueError("깨짐")).model_dump() == {
        "schema_version": 1,
        "error": "ValueError",
    }
