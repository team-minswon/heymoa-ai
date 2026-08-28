import json
from datetime import UTC, datetime
from typing import cast

from heymoa.application.dto.live_context import (
    AmendDelta,
    ClassificationResult,
    ClassificationSnapshot,
    CorrectDelta,
    CreateDelta,
    DroppedDelta,
    ReaffirmDelta,
    RenderedLine,
    ResolvedDelta,
    ResolveDelta,
    ResolvedEvidence,
    ResolveResult,
    RetractDelta,
    ShortlistedCandidate,
)
from heymoa.application.dto.live_dispatch import PreparedApply
from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.domain.value_objects.live_context import (
    CandidateKind,
    DropReason,
    EvidenceRole,
    LineSource,
    SelectionChannel,
)
from heymoa.infrastructure.server.live_context_payload import CanonicalApplyPayloadCodec

RUN_KEY = parse_tsid("0K9GVJT2C4Q2A")
TARGET = parse_tsid("0K9GVJT2C4Q2B")
SEGMENT = parse_tsid("0K9GVJT2C4Q2C")
STARTED_AT = datetime(2026, 8, 21, 1, 2, 3, 123000, tzinfo=UTC)
COMPLETED_AT = datetime(2026, 8, 21, 1, 2, 3, 456000, tzinfo=UTC)


def _snapshot(**overrides: object) -> ClassificationSnapshot:
    values: dict[str, object] = {
        "snapshot_key": "a" * 64,
        "note_id": parse_tsid("0K9GVJT2C4Q2D"),
        "meeting_ended": False,
        "max_sequence": 1,
        "boundary_sequence": None,
        "from_sequence": 1,
        "to_sequence": 1,
        "context_from_sequence": None,
        "batch": (),
        "before_sequence": (),
        "candidates": (),
    }
    values.update(overrides)
    return ClassificationSnapshot(**values)  # type: ignore[arg-type]


def _line() -> RenderedLine:
    return RenderedLine(1, LineSource.BATCH, SEGMENT, 1, 0, 4, "b" * 64)


def _evidence(role: EvidenceRole = EvidenceRole.SUPPORTS) -> tuple[ResolvedEvidence, ...]:
    return (ResolvedEvidence(role, _line()),)


def _result(
    *,
    deltas: tuple[ResolvedDelta, ...] = (),
    drops: tuple[DroppedDelta, ...] = (),
    semantic_unit_count: int = 0,
) -> ClassificationResult:
    return ClassificationResult(
        raw_delta_count=len(deltas) + len(drops),
        deltas=deltas,
        drops=drops,
        line_map=(_line(),) if deltas else (),
        shortlist=(ShortlistedCandidate(1, TARGET, SelectionChannel.SEMANTIC),) if deltas else (),
        partial_invalid=bool(drops),
        semantic_unit_count=semantic_unit_count,
        raw_delta_saturated=len(deltas) + len(drops) == 7,
        semantic_unit_saturated=semantic_unit_count == 7,
        model_version="model-v1",
        prompt_version="prompt-v1",
        tokenizer_version="tokenizer-v1",
        shortlist_version="v1",
    )


async def _prepare(
    result: ClassificationResult,
    *,
    snapshot: ClassificationSnapshot | None = None,
    run_key: str = RUN_KEY.to_string(),
    started_at: datetime = STARTED_AT,
    completed_at: datetime = COMPLETED_AT,
) -> PreparedApply:
    return await CanonicalApplyPayloadCodec().prepare(
        snapshot or _snapshot(),
        result,
        run_key=run_key,
        run_started_at=started_at,
        run_completed_at=completed_at,
    )


def _all_operations() -> tuple[ResolvedDelta, ...]:
    return (
        CreateDelta(0, CandidateKind.AGENDA, "Cafe\u0301", _evidence(), (_line(),)),
        AmendDelta(1, TARGET, 1, "amend", _evidence(), (_line(),)),
        CorrectDelta(
            2,
            TARGET,
            1,
            "correct",
            _evidence() + _evidence(EvidenceRole.REFUTES),
            (_line(),),
        ),
        RetractDelta(3, TARGET, 1, _evidence(EvidenceRole.RETRACTS), (_line(),)),
        ResolveDelta(
            4,
            TARGET,
            1,
            (
                ResolveResult(0, CandidateKind.DECISION, "answer", _evidence(), (_line(),)),
                ResolveResult(1, CandidateKind.INSIGHT, "detail", _evidence(), (_line(),)),
            ),
        ),
        ReaffirmDelta(5, TARGET, 1, _evidence(), (_line(),)),
    )


def _all_result() -> ClassificationResult:
    drops = (
        DroppedDelta(
            6,
            DropReason.SCHEMA_INVALID,
            {
                "operation": "MALICIOUS_SELF_REPORT",
                "nested": {"e\u0301": "Cafe\u0301"},
                "numbers": [True, 1, 1.5],
            },
        ),
    )
    return _result(deltas=_all_operations(), drops=drops, semantic_unit_count=7)


async def _all_body() -> dict[str, object]:
    return cast(dict[str, object], json.loads((await _prepare(_all_result())).payload))
