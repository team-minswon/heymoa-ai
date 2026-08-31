from dataclasses import dataclass, replace
from typing import Any, get_args

import pytest

from heymoa.application.dto.live_context import (
    CandidateHead,
    ClassificationResult,
    ClassificationSnapshot,
    CorrectDelta,
    CreateDelta,
    RenderedLine,
    ResolveDelta,
    ShortlistedCandidate,
    TranscriptSegment,
)
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    CandidateStatus,
    CloseReason,
    DropReason,
    EvidenceRole,
    LineSource,
    Operation,
    SelectionChannel,
)
from heymoa.infrastructure.agent.live.contract.project import ProjectedOutput
from heymoa.infrastructure.agent.live.contract.wire import Evidence as ModelEvidence
from heymoa.infrastructure.agent.live.contract.wire import ModelDelta
from heymoa.infrastructure.agent.live.inputs.context import RenderedContext
from heymoa.infrastructure.agent.live.inputs.retrieve import Retrieved
from heymoa.infrastructure.agent.live.reading.resolve import resolve
from heymoa.infrastructure.agent.live.reading.validation import InvalidDeltaError, validate_roles

_WIRE_OPERATIONS = tuple(
    get_args(member.model_fields["operation"].annotation)[0]
    for member in get_args(get_args(ModelDelta)[0])
)
"""wire 계약이 실제로 내보내는 연산 이름입니다. 새 연산이 늘면 여기가 먼저 늘어납니다."""


@dataclass(frozen=True)
class _Versions:
    model_version: str = "model-v1"
    prompt_version: str = "prompt-v1"
    tokenizer_version: str = "tokenizer-v1"
    shortlist_version: str = "v1"


VERSIONS = _Versions()
POLICY = ClassificationPolicy()


class _Tokenizer(TokenCodec):
    def __init__(self, heavy: str | None = None) -> None:
        self._heavy = heavy

    @property
    def version(self) -> str:
        return "tokenizer-v1"

    def size_of(self, text: str) -> int:
        return 513 if text == self._heavy else len(text)

    def longest_suffix(self, text: str, limit: int) -> tuple[str, int]:
        suffix = text[-limit:]
        return suffix, len(text) - len(suffix)


TOKENIZER = _Tokenizer()


def _candidate(
    ordinal: int,
    kind: CandidateKind = CandidateKind.DECISION,
    *,
    revision: int = 9,
    content: str = "Café",
    status: CandidateStatus = CandidateStatus.OPEN,
    close_reason: CloseReason | None = None,
) -> CandidateHead:
    return CandidateHead(
        candidate_id=parse_tsid(f"0K9GVJT2C4Q{ordinal + 2:02X}"),
        ordinal=ordinal,
        revision=revision,
        kind=kind,
        status=status,
        close_reason=close_reason,
        content=content,
        created_sequence=1,
        last_evidence_sequence=2,
        ai_semantic_revision_count=0,
    )


def _snapshot() -> ClassificationSnapshot:
    segment = TranscriptSegment(parse_tsid("0K9GVJT2C4Q0A"), 2, "현재 배치")
    return ClassificationSnapshot(
        snapshot_key="a" * 64,
        note_id=parse_tsid("0HZX2K7M9Q4AF"),
        meeting_ended=False,
        max_sequence=2,
        boundary_sequence=None,
        from_sequence=2,
        to_sequence=2,
        batch=(segment,),
        context_from_sequence=1,
        before_sequence=(TranscriptSegment(parse_tsid("0HZX2K7M9Q4AH"), 1, "이전 발화"),),
        candidates=(
            _candidate(1),
            _candidate(2, CandidateKind.QUESTION, revision=4, content="배포했나요?"),
            _candidate(
                3,
                status=CandidateStatus.CLOSED,
                close_reason=CloseReason.RETRACTED,
            ),
            _candidate(4, content="다른 후보"),
        ),
    )


def _context() -> RenderedContext:
    return RenderedContext(
        window_texts=("이전 발화",),
        batch_texts=("현재 배치",),
        line_map=(
            RenderedLine(
                line=1,
                source=LineSource.WINDOW,
                segment_id=parse_tsid("0HZX2K7M9Q4AH"),
                sequence=1,
                start_offset=0,
                end_offset=5,
                rendered_text_hash="b" * 64,
            ),
            RenderedLine(
                line=2,
                source=LineSource.BATCH,
                segment_id=parse_tsid("0K9GVJT2C4Q0A"),
                sequence=2,
                start_offset=0,
                end_offset=5,
                rendered_text_hash="c" * 64,
            ),
        ),
    )


def _retrieved() -> Retrieved:
    heads = _snapshot().candidates[:3]
    return Retrieved(
        heads=heads,
        items=tuple(
            ShortlistedCandidate(head.ordinal, head.candidate_id, SelectionChannel.IDENTIFIER)
            for head in heads
        ),
    )


def _evidence(role: str = "SUPPORTS", line: int = 2) -> dict[str, object]:
    return {"role": role, "line": line}


def _create(
    *,
    content: str = "금요일에 배포한다",
    evidence: list[dict[str, object]] | None = None,
    context_anchors: list[int] | None = None,
) -> dict[str, object]:
    return {
        "operation": "CREATE",
        "resultKind": "DECISION",
        "content": content,
        "evidence": evidence if evidence is not None else [_evidence()],
        "contextAnchors": context_anchors if context_anchors is not None else [],
    }


def _amend(
    ordinal: int,
    *,
    revision: int = 9,
    content: str = "토요일에 배포한다",
) -> dict[str, object]:
    return {
        "operation": "AMEND",
        "targetOrdinal": ordinal,
        "expectedTargetRevision": revision,
        "content": content,
        "evidence": [_evidence()],
        "contextAnchors": [],
    }


def _correct(ordinal: int, *, content: str = "정정한 결정") -> dict[str, object]:
    return {
        "operation": "CORRECT",
        "targetOrdinal": ordinal,
        "expectedTargetRevision": 9,
        "content": content,
        "evidence": [_evidence(), _evidence("REFUTES")],
        "contextAnchors": [],
    }


def _reaffirm(ordinal: int, *, revision: int = 9) -> dict[str, object]:
    return {
        "operation": "REAFFIRM",
        "targetOrdinal": ordinal,
        "expectedTargetRevision": revision,
        "evidence": [_evidence()],
        "contextAnchors": [],
    }


def _resolve(
    *results: dict[str, object],
    ordinal: int = 2,
    revision: int = 4,
) -> dict[str, object]:
    return {
        "operation": "RESOLVE",
        "targetOrdinal": ordinal,
        "expectedTargetRevision": revision,
        "results": list(results),
    }


def _result(
    *,
    kind: str = "STATUS_REPORT",
    content: str = "배포를 완료했다",
    evidence: list[dict[str, object]] | None = None,
    context_anchors: list[int] | None = None,
) -> dict[str, object]:
    return {
        "resultKind": kind,
        "content": content,
        "evidence": evidence if evidence is not None else [_evidence()],
        "contextAnchors": context_anchors if context_anchors is not None else [],
    }


def _run(
    *deltas: Any,
    tokenizer: TokenCodec = TOKENIZER,
    snapshot: ClassificationSnapshot | None = None,
    raw_count: int | None = None,
) -> ClassificationResult:
    """`project` 가 이미 연산을 파생한 뒤입니다. 여기 남는 일은 계약 검증뿐입니다.

    `raw_count` 는 모델이 낸 **명제 수**입니다. 보통 delta 수와 같지만 RESOLVE 묶기가
    끼면 갈라지므로, 포화를 보는 테스트가 직접 줍니다.
    """
    return resolve(
        ProjectedOutput(tuple(deltas), (), len(deltas) if raw_count is None else raw_count),
        snapshot or _snapshot(),
        _context(),
        _retrieved(),
        VERSIONS,
        tokenizer,
        POLICY,
    )


def test_schema_invalid_item만_drop하고_유효_item은_보존한다() -> None:
    invalid = {"operation": "AMEND", "unexpected": True}

    result = _run(_create(), invalid)

    assert [delta.operation for delta in result.deltas] == [Operation.CREATE]
    assert result.drops[0].reason is DropReason.SCHEMA_INVALID
    assert result.drops[0].raw_delta == invalid
    assert result.drops[0].output_ordinal == 1


def test_존재하지_않는_line은_unknown_line으로_drop한다() -> None:
    result = _run(_create(evidence=[_evidence(line=99)]))

    assert result.deltas == ()
    assert result.drops[0].reason is DropReason.UNKNOWN_LINE


def test_window_line을_semantic_evidence로_쓰면_drop한다() -> None:
    result = _run(_create(evidence=[_evidence(line=1)]))

    assert result.drops[0].reason is DropReason.INVALID_LINE_SOURCE


def test_window_은_역할과_무관하게_인용할_수_없다() -> None:
    """줄이 BATCH 인지만 봅니다. **role 은 안 봅니다.**

    한때 `REFERENCES` 만 WINDOW 를 가리킬 수 있었습니다. 그때는 모델이 WINDOW 줄번호를
    볼 수 있었기 때문입니다. 지금은 WINDOW 에 번호가 없어(`render.py`) 가리킬 방법이
    없고, 그 예외는 role 이 유효성을 가르는 자리만 남깁니다.
    """
    for role in ("REFERENCES", "SUPPORTS"):
        result = _run(_create(evidence=[_evidence(role, 1)]))

        assert result.drops[0].reason is DropReason.INVALID_LINE_SOURCE, role


def test_operation에_안_맞는_역할은_그_항목만_drop한다() -> None:
    """server `ContextApplyValidator` 와 같은 규칙입니다.

    어긴 항목만 죽고 payload 는 나갑니다. 여기서 안 걸러내면 apply 전체가 422 로 거절되어
    **항목 하나 때문에 배치 전체**를 잃습니다.
    """
    for role in ("REFERENCES", "CONDITIONS", "RETRACTS", "REFUTES"):
        result = _run(_create(evidence=[_evidence(role, 2)]), _amend(1))

        assert result.drops[0].reason is DropReason.INVALID_EVIDENCE_ROLE, role
        assert [delta.operation for delta in result.deltas] == [Operation.AMEND], role


def test_supports_없는_correct는_drop한다() -> None:
    correct = _correct(1)
    correct["evidence"] = [_evidence("REFUTES")]

    result = _run(correct)

    assert result.drops[0].reason is DropReason.INVALID_EVIDENCE_ROLE


def test_retract는_retracts만_받는다() -> None:
    retract: dict[str, object] = {
        "operation": "RETRACT",
        "targetOrdinal": 1,
        "expectedTargetRevision": 9,
        "evidence": [_evidence("SUPPORTS")],
        "contextAnchors": [],
    }

    result = _run(retract)

    assert result.drops[0].reason is DropReason.INVALID_EVIDENCE_ROLE


def test_amend는_conditions를_받고_refutes는_받지_않는다() -> None:
    conditions = _amend(1)
    conditions["evidence"] = [_evidence("CONDITIONS")]
    refutes = _amend(1)
    refutes["evidence"] = [_evidence("REFUTES")]

    assert [delta.operation for delta in _run(conditions).deltas] == [Operation.AMEND]
    assert _run(refutes).drops[0].reason is DropReason.INVALID_EVIDENCE_ROLE


def test_resolve_result의_역할도_create와_같은_규칙을_받는다() -> None:
    result = _run(_resolve(_result(evidence=[_evidence("CONDITIONS")])))

    assert result.drops[0].reason is DropReason.INVALID_EVIDENCE_ROLE


def test_reaffirm에_conditions가_섞이면_drop한다() -> None:
    """필수 role 이 있어도 **허용 밖이 하나 섞이면** server 가 payload 전체를 거절합니다."""
    reaffirm = _reaffirm(1)
    reaffirm["evidence"] = [_evidence(), _evidence("CONDITIONS")]

    result = _run(reaffirm)

    assert result.drops[0].reason is DropReason.INVALID_EVIDENCE_ROLE


def test_retract에_supports가_섞이면_drop한다() -> None:
    retract: dict[str, object] = {
        "operation": "RETRACT",
        "targetOrdinal": 1,
        "expectedTargetRevision": 9,
        "evidence": [_evidence("RETRACTS"), _evidence()],
        "contextAnchors": [],
    }

    result = _run(retract)

    assert result.drops[0].reason is DropReason.INVALID_EVIDENCE_ROLE


def test_evidence_상한을_채운_correct는_파생을_못_받아_drop된다() -> None:
    """투영이 3건에서 SUPPORTS 파생을 포기하는 자리입니다(`project._with_supports`).

    포기한 뒤 여기서 안 걸리면 그 payload 가 그대로 나가 배치 전체가 422 를 받습니다.
    """
    saturated = _correct(1)
    saturated["evidence"] = [_evidence("REFUTES", 2) for _ in range(3)]

    result = _run(saturated, _create())

    assert result.drops[0].reason is DropReason.INVALID_EVIDENCE_ROLE


def test_상한_correct를_drop해도_같은_출력의_다른_delta는_산다() -> None:
    saturated = _correct(1)
    saturated["evidence"] = [_evidence("REFUTES", 2) for _ in range(3)]

    result = _run(saturated, _create())

    assert [delta.operation for delta in result.deltas] == [Operation.CREATE]


@pytest.mark.parametrize(
    "delta",
    [
        {
            "operation": "AMEND",
            "targetOrdinal": 1,
            "expectedTargetRevision": 9,
            "content": "토요일에 배포한다",
            "evidence": [_evidence("REFUTES", 1)],
            "contextAnchors": [],
        },
        {
            "operation": "RESOLVE",
            "targetOrdinal": 2,
            "expectedTargetRevision": 4,
            "results": [_result(evidence=[_evidence("CONDITIONS", 1)])],
        },
    ],
    ids=["target_change", "resolve_result"],
)
def test_role이_어긋나도_window_인용이_먼저_걸린다(delta: dict[str, object]) -> None:
    """줄 출처가 role 판정보다 앞입니다. 순서가 뒤집히면 **WINDOW 인용이라는 사실이
    사유에서 사라져** 없는 role 문제를 고치러 갑니다."""
    result = _run(delta)

    assert result.drops[0].reason is DropReason.INVALID_LINE_SOURCE


@pytest.mark.parametrize("operation", _WIRE_OPERATIONS)
def test_모든_wire_연산이_role_표에_있다(operation: str) -> None:
    """표에 없는 연산은 drop 이 아니라 `KeyError` 로 나갑니다 — 항목 하나가 아니라
    **배치 전체**가 죽습니다. 연산을 늘리면 표도 같이 늘려야 합니다."""
    with pytest.raises(InvalidDeltaError):
        validate_roles(operation, (ModelEvidence(role="REFERENCES", line=1),))


def test_correct의_같은_batch_line은_supports와_refutes를_함께_담을_수_있다() -> None:
    result = _run(_correct(1))

    assert len(result.deltas) == 1
    delta = result.deltas[0]
    assert isinstance(delta, CorrectDelta)
    assert [item.role for item in delta.evidence] == [
        EvidenceRole.SUPPORTS,
        EvidenceRole.REFUTES,
    ]


def test_spec이_금지하지_않은_exact_line_중복을_임의로_drop하지_않는다() -> None:
    result = _run(
        _create(
            evidence=[_evidence(), _evidence()],
            context_anchors=[1, 1],
        )
    )

    delta = result.deltas[0]
    assert isinstance(delta, CreateDelta)
    assert [item.line.line for item in delta.evidence] == [2, 2]
    assert [line.line for line in delta.context_anchors] == [1, 1]


def test_batch_line을_context_anchor로_쓰면_drop한다() -> None:
    result = _run(_create(context_anchors=[2]))

    assert result.drops[0].reason is DropReason.INVALID_LINE_SOURCE


def test_shortlist에_없는_target은_unknown_ordinal로_drop한다() -> None:
    result = _run(_amend(4))

    assert result.drops[0].reason is DropReason.UNKNOWN_ORDINAL


def test_closed_target은_해소하지_않는다() -> None:
    result = _run(_amend(3))

    assert result.drops[0].reason is DropReason.CLOSED_TARGET


def test_model_revision이_snapshot_head와_다르면_drop한다() -> None:
    result = _run(_amend(1, revision=8))

    assert result.drops[0].reason is DropReason.INVALID_TARGET_REVISION


def test_target_revision은_shortlist_사본이_아니라_snapshot_head를_기준으로_한다() -> None:
    snapshot = _snapshot()
    changed = replace(snapshot.candidates[0], revision=10)
    snapshot = replace(snapshot, candidates=(changed, *snapshot.candidates[1:]))

    result = _run(_amend(1, revision=9), snapshot=snapshot)

    assert result.deltas == ()
    assert result.drops[0].reason is DropReason.INVALID_TARGET_REVISION


def test_resolve_target은_question이어야_한다() -> None:
    result = _run(_resolve(_result(), ordinal=1, revision=9))

    assert result.drops[0].reason is DropReason.INVALID_TARGET_KIND


def test_amend와_correct의_nfc_content가_head와_같으면_drop한다() -> None:
    result = _run(_amend(1, content="Cafe\u0301"))

    assert result.drops[0].reason is DropReason.OPERATION_INVARIANT


def test_content는_codepoint를_넘지_않아도_tokenizer_512를_넘으면_drop한다() -> None:
    heavy = "짧지만 토큰이 많은 content"
    tokenizer = _Tokenizer(heavy)

    outputs = (
        _create(content=heavy),
        _amend(1, content=heavy),
        _correct(1, content=heavy),
        _resolve(_result(content=heavy)),
    )

    for output in outputs:
        result = _run(output, tokenizer=tokenizer)
        assert result.deltas == ()
        assert result.drops[0].reason is DropReason.OPERATION_INVARIANT


def test_같은_target을_두번_쓰면_해당_delta만_모두_drop한다() -> None:
    result = _run(_amend(1), _reaffirm(1), _create())

    assert [drop.reason for drop in result.drops] == [
        DropReason.DUPLICATE_TARGET,
        DropReason.DUPLICATE_TARGET,
    ]
    assert [delta.operation for delta in result.deltas] == [Operation.CREATE]


def test_resolve_result_하나의_line이_invalid면_delta_전체를_drop한다() -> None:
    result = _run(
        _resolve(
            _result(),
            _result(content="별도 결과", evidence=[_evidence(line=99)]),
        )
    )

    assert result.deltas == ()
    assert result.drops[0].reason is DropReason.UNKNOWN_LINE


def test_resolve의_nfc_kind_content_중복은_delta_전체를_drop한다() -> None:
    result = _run(
        _resolve(
            _result(content="Café"),
            _result(content="Cafe\u0301"),
        )
    )

    assert result.deltas == ()
    assert result.drops[0].reason is DropReason.OPERATION_INVARIANT


def test_resolve는_target_id와_result_ordinal을_해소한다() -> None:
    result = _run(
        _resolve(
            _result(),
            _result(kind="DECISION", content="A안으로 간다"),
        )
    )

    delta = result.deltas[0]
    assert isinstance(delta, ResolveDelta)
    assert delta.operation is Operation.RESOLVE
    assert delta.target_candidate_id == _snapshot().candidates[1].candidate_id
    assert delta.expected_target_revision == 4
    assert [item.result_ordinal for item in delta.results] == [0, 1]
    assert [item.result_kind for item in delta.results] == [
        CandidateKind.STATUS_REPORT,
        CandidateKind.DECISION,
    ]


def test_semantic_unit_7을_넘는_resolve는_자르지_않고_전체_drop한다() -> None:
    result = _run(
        *[_create(content=f"결정 {index}") for index in range(6)],
        _resolve(_result(), _result(kind="AGENDA", content="다음 안건")),
    )

    assert len(result.deltas) == 6
    assert result.drops[0].reason is DropReason.SEMANTIC_UNIT_LIMIT
    assert result.semantic_unit_count == 6
    assert result.raw_delta_saturated is True
    assert result.semantic_unit_saturated is True
    assert result.partial_invalid is True


def test_unit_limit_drop_뒤의_작은_delta는_남은_예산에_넣는다() -> None:
    result = _run(
        *[_create(content=f"결정 {index}") for index in range(5)],
        _resolve(_result(), _result(kind="AGENDA", content="다음 안건"), _result(content="상태")),
        _create(content="마지막 결정"),
    )

    assert len(result.deltas) == 6
    assert result.deltas[-1].operation is Operation.CREATE
    assert result.drops[0].output_ordinal == 5
    assert result.semantic_unit_count == 6


def test_accepted_unit이_정확히_7이면_saturation_flag를_켠다() -> None:
    result = _run(*[_create(content=f"결정 {index}") for index in range(7)])

    assert result.semantic_unit_count == 7
    assert result.raw_delta_saturated is True
    assert result.semantic_unit_saturated is True
    assert result.partial_invalid is False


def test_empty_output은_count와_flag가_모두_비어_있다() -> None:
    result = _run()

    assert result.raw_delta_count == 0
    assert result.semantic_unit_count == 0
    assert result.deltas == ()
    assert result.drops == ()
    assert result.partial_invalid is False
    assert result.raw_delta_saturated is False
    assert result.semantic_unit_saturated is False


def test_all_invalid도_raw_count와_version_provenance를_보존한다() -> None:
    result = _run({"operation": "AMEND", "unexpected": True})

    assert result.raw_delta_count == 1
    assert result.semantic_unit_count == 0
    assert result.partial_invalid is True
    assert result.model_version == "model-v1"
    assert result.prompt_version == "prompt-v1"
    assert result.tokenizer_version == "tokenizer-v1"
    assert result.shortlist_version == "v1"
    assert result.line_map == _context().line_map
    assert result.shortlist == _retrieved().items
