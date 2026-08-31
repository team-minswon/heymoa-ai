"""모델 출력을 wire 6연산으로 투영하는 계약입니다.

가장 크게 지키는 것은 **슬롯이 렌더와 투영을 잇는 유일한 끈**이라는 것입니다. 모델은
전역 ordinal 을 못 봅니다 — `target: 3` 은 "shortlist 셋째 칸"이지 "후보 3번"이 아닙니다.
두 곳이 다른 목록을 보면 delta 가 죽는 게 아니라 **엉뚱한 후보에 붙습니다.**
"""

from typing import Any

from heymoa.application.dto.live_context import CandidateHead, ShortlistedCandidate
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    DropReason,
    SelectionChannel,
)
from heymoa.infrastructure.agent.live.contract.output import RawOutput, parse_output
from heymoa.infrastructure.agent.live.contract.project import project
from heymoa.infrastructure.agent.live.inputs.render import open_slots
from heymoa.infrastructure.agent.live.inputs.retrieve import Retrieved

_IDS = ("0K9GVJT2C4Q2B", "0K9GVJT2C4Q2C", "0K9GVJT2C4Q2D")


def _head(
    ordinal: int,
    *,
    kind: CandidateKind = CandidateKind.DECISION,
    revision: int = 4,
    status: CandidateStatus = CandidateStatus.OPEN,
) -> CandidateHead:
    return CandidateHead(
        candidate_id=parse_tsid(_IDS[ordinal - 1]),
        ordinal=ordinal,
        revision=revision,
        kind=kind,
        status=status,
        close_reason=None,
        content=f"후보 {ordinal}",
        created_sequence=1,
        last_evidence_sequence=1,
        ai_semantic_revision_count=0,
    )


def _create(**extra: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "kind": "DECISION",
        "content": "금요일에 배포한다",
        "answers": None,
        "evidence": [{"role": "SUPPORTS", "line": 1}],
    }
    value.update(extra)
    return value


def _update(**extra: Any) -> dict[str, Any]:
    value: dict[str, Any] = {
        "target": 1,
        "mode": "REPLACE",
        "content": "토요일에 배포한다",
        "evidence": [{"role": "SUPPORTS", "line": 1}],
    }
    value.update(extra)
    return value


def _project(
    *,
    creates: list[dict[str, Any]] | None = None,
    updates: list[dict[str, Any]] | None = None,
    slots: tuple[CandidateHead, ...] = (),
    window_count: int = 0,
) -> Any:
    parsed = parse_output(
        RawOutput.model_validate(
            {"analysis": "봅니다", "creates": creates or [], "updates": updates or []}
        )
    )
    heads = {head.ordinal: head for head in slots} or {1: _head(1)}
    return project(parsed, slots or (_head(1),), heads, window_count)


# --- 슬롯을 전역 ordinal 로 되돌린다 -------------------------------------


def test_슬롯은_ordinal이_아니라_shortlist_안의_자리다() -> None:
    """RRF 순위 순서지 ordinal 순이 아닙니다. `target: 1` 이 후보 1번이라는 뜻이 아닙니다."""
    slots = (_head(3), _head(1), _head(2))

    projected = _project(updates=[_update(target=1)], slots=slots)

    assert projected.deltas[0]["targetOrdinal"] == 3


def test_슬롯이_범위_밖이면_존재하지_않는_ordinal을_낸다() -> None:
    """실값 enum 이 문법으로 막던 것을 사후로 내렸습니다 — `UNKNOWN_ORDINAL` 로 걸립니다."""
    projected = _project(updates=[_update(target=9)], slots=(_head(1),))

    assert projected.deltas[0]["targetOrdinal"] == 0


def test_렌더와_투영이_같은_목록을_본다() -> None:
    """`open_slots` 한 곳에서 만들고 양쪽이 씁니다. 두 곳에서 따로 거르면 슬롯이 어긋납니다."""
    retrieved = Retrieved(
        heads=(_head(1), _head(2, status=CandidateStatus.CLOSED), _head(3)),
        items=tuple(
            ShortlistedCandidate(
                ordinal, parse_tsid(_IDS[ordinal - 1]), SelectionChannel.IDENTIFIER
            )
            for ordinal in (1, 2, 3)
        ),
    )
    slots = open_slots(retrieved)

    projected = _project(updates=[_update(target=2)], slots=slots)

    assert projected.deltas[0]["targetOrdinal"] == 3, "CLOSED 를 뺀 뒤의 둘째 칸이다"


def test_줄번호는_window_수만큼_밀어_전역으로_되돌린다() -> None:
    """모델은 batch 안 1..N 을 씁니다. batch 는 line_map 의 꼬리입니다."""
    projected = _project(creates=[_create()], window_count=7)

    assert [item["line"] for item in projected.deltas[0]["evidence"]] == [8]


# --- 연산을 파생한다 ----------------------------------------------------


def test_REFUTES가_있으면_CORRECT_없으면_AMEND다() -> None:
    """정정인지 보완인지를 모델에게 다시 묻지 않습니다. evidence 가 이미 말했습니다."""
    refuting = _update(evidence=[{"role": "SUPPORTS", "line": 1}, {"role": "REFUTES", "line": 1}])

    assert _project(updates=[_update()]).deltas[0]["operation"] == "AMEND"
    assert _project(updates=[refuting]).deltas[0]["operation"] == "CORRECT"


def test_CORRECT에_SUPPORTS가_없으면_첫_REFUTES와_같은_줄로_파생한다() -> None:
    """정정의 정의상 옛 내용을 뒤집는 그 발화가 새 내용의 근거입니다.

    파생하지 않으면 server 가 SUPPORTS 없는 CORRECT 를 거절하고, 우리는 그 전에 항목을
    drop 합니다 — 정정 하나를 통째로 잃습니다.
    """
    refutes_only = _update(evidence=[{"role": "REFUTES", "line": 2}])

    projected = _project(updates=[refutes_only], window_count=7)

    assert projected.deltas[0]["evidence"] == [
        {"role": "REFUTES", "line": 9},
        {"role": "SUPPORTS", "line": 9},
    ]


def test_REFUTES가_여럿이면_첫_줄에_SUPPORTS를_단다() -> None:
    """어느 줄을 근거로 삼았는지가 뒤 줄로 밀리면 후보 이력이 다른 발화를 가리킵니다."""
    two = _update(evidence=[{"role": "REFUTES", "line": 3}, {"role": "REFUTES", "line": 1}])

    projected = _project(updates=[two])

    assert projected.deltas[0]["evidence"][-1] == {"role": "SUPPORTS", "line": 3}


def test_이미_SUPPORTS가_있으면_파생하지_않는다() -> None:
    """모델이 낸 근거를 늘리지 않습니다. 파생은 없을 때만 하는 보충입니다."""
    both = _update(evidence=[{"role": "SUPPORTS", "line": 1}, {"role": "REFUTES", "line": 2}])

    projected = _project(updates=[both])

    assert projected.deltas[0]["evidence"] == [
        {"role": "SUPPORTS", "line": 1},
        {"role": "REFUTES", "line": 2},
    ]


def test_AMEND에는_SUPPORTS를_파생하지_않는다() -> None:
    """파생은 CORRECT 의 불변식을 메우는 것입니다. REFUTES 가 없는 연산에 걸면 파생할
    줄 자체가 없어 투영이 통째로 터집니다."""
    conditions = _update(evidence=[{"role": "CONDITIONS", "line": 1}])

    projected = _project(updates=[conditions])

    assert projected.deltas[0]["evidence"] == [{"role": "CONDITIONS", "line": 1}]


def test_evidence가_상한이면_SUPPORTS를_파생하지_않는다() -> None:
    """3건이 상한입니다. 넘겨 보내면 스키마가 막고, 그 자리는 drop 이 받습니다."""
    full = _update(evidence=[{"role": "REFUTES", "line": line} for line in (1, 2, 3)])

    projected = _project(updates=[full])

    assert [item["role"] for item in projected.deltas[0]["evidence"]] == ["REFUTES"] * 3


def test_CLOSE는_RETRACT_CONFIRM은_REAFFIRM이다() -> None:
    close = _project(
        updates=[_update(mode="CLOSE", content=None, evidence=[{"role": "RETRACTS", "line": 1}])]
    )
    confirm = _project(updates=[_update(mode="CONFIRM", content=None)])

    assert close.deltas[0]["operation"] == "RETRACT"
    assert confirm.deltas[0]["operation"] == "REAFFIRM"


def test_후보를_안_바꾸는_연산은_content를_싣지_않는다() -> None:
    projected = _project(updates=[_update(mode="CONFIRM", content=None)])

    assert "content" not in projected.deltas[0]


def test_같은_질문을_가리키는_답들은_한_RESOLVE로_묶인다() -> None:
    """질문 해소가 apply 단위로 원자적이어야 하는 요구와 자동으로 맞습니다."""
    slots = (_head(1, kind=CandidateKind.QUESTION),)

    projected = _project(
        creates=[
            _create(kind="STATUS_REPORT", content="답 하나", answers=1),
            _create(kind="STATUS_REPORT", content="답 둘", answers=1),
        ],
        slots=slots,
    )

    assert [delta["operation"] for delta in projected.deltas] == ["RESOLVE"]
    assert len(projected.deltas[0]["results"]) == 2


def test_expectedTargetRevision은_snapshot이_채운다() -> None:
    """모델이 옮겨 적게 하지 않습니다 — 실측에서 `INVALID_TARGET_REVISION` 이 4건 났습니다."""
    projected = _project(updates=[_update()], slots=(_head(1, revision=9),))

    assert projected.deltas[0]["expectedTargetRevision"] == 9


# --- 어긴 것을 조용히 버리지 않는다 -------------------------------------


def test_같은_target을_두_번_가리켜도_여기서_먹지_않는다() -> None:
    """`resolve` 가 `DUPLICATE_TARGET` 으로 잡는 계약입니다. 여기서 먼저 건너뛰면
    그 사유가 안 남아 조용히 사라집니다."""
    projected = _project(updates=[_update(), _update()])

    assert len(projected.deltas) == 2


def test_어긴_항목은_사유로_남는다() -> None:
    projected = _project(creates=[_create(content="")])

    assert [drop.reason for drop in projected.drops] == [DropReason.SCHEMA_INVALID]


def test_raw_count는_묶은_뒤의_delta_수다() -> None:
    """server 가 `deltas + drops` 로 다시 계산해 대조합니다.

    모델이 낸 항목 수를 보내면 RESOLVE 로 묶인 cycle 마다 그 대조가 어긋나서 apply 전체가
    `REJECTED_INVALID` 입니다. 묶기 전 개수를 알고 싶으면 `semantic_unit_count` 입니다.
    """
    slots = (_head(1, kind=CandidateKind.QUESTION),)

    projected = _project(
        creates=[
            _create(kind="STATUS_REPORT", content="답 하나", answers=1),
            _create(kind="STATUS_REPORT", content="답 둘", answers=1),
        ],
        slots=slots,
    )

    assert (len(projected.deltas), projected.raw_count) == (1, 1)


def test_raw_count는_버린_것까지_센다() -> None:
    """drop 도 `deltas + drops` 의 한쪽입니다. 빼면 같은 대조가 어긋납니다."""
    projected = _project(creates=[_create(), _create(content="")])

    assert (len(projected.deltas), len(projected.drops), projected.raw_count) == (1, 1, 2)
