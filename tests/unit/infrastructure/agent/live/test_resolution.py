from dataclasses import dataclass, replace
from typing import Any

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
from heymoa.application.interfaces.live.model import ModelClassification
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.classification import ClassificationPolicy
from heymoa.application.services.live.budget import within_budget
from heymoa.application.services.live.context import RenderedContext
from heymoa.application.services.live.shortlist import ShortlistResult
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
from heymoa.infrastructure.agent.live.model import resolve_outcomes
from heymoa.infrastructure.agent.live.schema import RawModelOutput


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


def _shortlist() -> ShortlistResult:
    heads = _snapshot().candidates[:3]
    return ShortlistResult(
        heads=heads,
        items=tuple(
            ShortlistedCandidate(head.ordinal, head.candidate_id, SelectionChannel.RECENT)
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
) -> ClassificationResult:
    context = _context()
    shortlist = _shortlist()
    outcomes = resolve_outcomes(
        RawModelOutput(deltas=list(deltas)),
        snapshot or _snapshot(),
        context,
        shortlist,
        tokenizer,
        POLICY,
    )
    classified = ModelClassification(outcomes, VERSIONS.model_version, VERSIONS.prompt_version)
    return within_budget(classified, context, shortlist, POLICY, tokenizer.version)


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


def test_batch_supports와_window_references를_함께_해소한다() -> None:
    result = _run(_create(evidence=[_evidence(), _evidence("REFERENCES", 1)], context_anchors=[1]))

    delta = result.deltas[0]
    assert isinstance(delta, CreateDelta)
    assert delta.operation is Operation.CREATE
    assert [item.role for item in delta.evidence] == [
        EvidenceRole.SUPPORTS,
        EvidenceRole.REFERENCES,
    ]
    assert [item.line.line for item in delta.evidence] == [2, 1]
    assert [line.line for line in delta.context_anchors] == [1]


def test_references만_있는_delta는_invalid_evidence_role로_drop한다() -> None:
    result = _run(_create(evidence=[_evidence("REFERENCES", 1)]))

    assert result.drops[0].reason is DropReason.INVALID_EVIDENCE_ROLE


def test_references와_context_anchor의_같은_window_line은_역할이_달라_허용한다() -> None:
    result = _run(_create(evidence=[_evidence(), _evidence("REFERENCES", 1)], context_anchors=[1]))

    assert len(result.deltas) == 1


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
    assert result.shortlist == _shortlist().items
