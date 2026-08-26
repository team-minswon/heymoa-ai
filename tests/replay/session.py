"""전사 한 세션을 cycle 로 재생합니다.

데이터 형식을 모릅니다. 부르는 쪽이 `Utterance` 열로 바꿔서 넘깁니다 — parquet·jsonl 읽기는
연구 저장소가 합니다. 이 모듈은 heymoa-ai 안에 있고 데이터셋을 들지 않습니다.

**도착을 시뮬레이션합니다.** 워커처럼 `poll_interval` 마다 tick 하고, 그 시각까지 확정된 segment 만
page 에 담습니다. 남은 전사를 통째로 넘기면 TOKEN prefix 가 항상 즉시 150 tok 을 찾아 TIME gate 가
영영 안 터집니다 — 실측에서는 TIME 이 지배하므로 그 재생은 A/B 를 무효화합니다.
"""

import hashlib
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

from heymoa.application.dto.live_context import (
    CandidateHead,
    ClassificationResult,
    ClassificationSnapshot,
    TranscriptSegment,
)
from heymoa.application.dto.live_segments import CommittedSegment, SegmentPage
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.live.tokenizer import TokenCodec
from heymoa.application.policies.live_batching import select_batch
from heymoa.domain.value_objects.live_batching import BatchGate
from tests.replay.ledger import LedgerViolationError, ReferenceLedger

__all__ = ["Cycle", "ReplayReport", "Utterance", "replay_session"]

_EPOCH = datetime(2026, 1, 1, tzinfo=UTC)
_WINDOW_SEGMENTS = 40
"""before_sequence 로 실어 보낼 직전 segment 수입니다. build_context 가 300 tok 로 다시 자릅니다."""


@dataclass(frozen=True, slots=True)
class Utterance:
    text: str
    finalized_after_ms: int
    """세션 시작 기준 확정 시각입니다. 데이터에 시각이 없으면 부르는 쪽이 합성합니다."""


@dataclass(frozen=True, slots=True)
class Cycle:
    index: int
    gate: BatchGate
    from_sequence: int
    to_sequence: int
    batch_tokens: int
    candidates_before: int
    snapshot: ClassificationSnapshot
    result: ClassificationResult | None = None
    error: str | None = None
    created: tuple[tuple[tuple[str, int], ...], ...] = ()
    """**delta 마다** 원장이 발급한 (candidateId, ordinal) 입니다. `result.deltas` 와 자리가 맞습니다.

    cycle 단위가 아닙니다. cycle 단위로 두면 한 cycle 의 delta 셋이 같은 후보 셋을 저마다
    주장해 합계가 부풀고, **어느 delta 가 어느 후보를 만들었는지가 사라집니다.**
    """
    applied: bool = False
    """원장이 이 run 을 받아들였나입니다.

    `created` 가 비었다는 것만으로는 **거절된 cycle 과 update 만 있던 cycle 을 못 가릅니다.**
    앞엣것은 보고에 남은 delta 가 원장에 없다는 뜻이고 뒤엣것은 정상입니다. 거절된 cycle 의
    마지막 AMEND 를 후보에 붙이는 사고가 그 구별이 없어서 납니다.
    """
    elapsed_ms: int = 0
    """`classify` 한 번의 벽시계입니다. **모델 시간이 아니라 cycle 전체입니다.**

    live 는 8초 deadline 인데 지금까지 모델 시간만 재고 검색·임베딩·검증은 안 쟀습니다.
    deadline 을 지키는지는 이 값이 정합니다.
    """


@dataclass(slots=True)
class ReplayReport:
    note_id: Tsid
    utterances: int
    cycles: list[Cycle] = field(default_factory=list)
    final_candidates: tuple[CandidateHead, ...] = ()
    ledger_violations: list[str] = field(default_factory=list)
    ordinals: dict[str, int] = field(default_factory=dict)
    """candidate_id → ordinal. delta 의 `target` 을 후보로 되짚는 데 씁니다."""

    @property
    def empty_cycles(self) -> int:
        """델타가 하나도 안 나온 cycle 입니다. **검출이 없었던 것과 다릅니다.**"""
        return sum(
            1 for cycle in self.cycles if cycle.result is not None and not cycle.result.deltas
        )

    @property
    def undetected_cycles(self) -> int:
        """detect 가 명제를 하나도 안 낸 cycle 입니다. **두 번째 호출이 없습니다.**

        `empty_cycles` 와 갈라야 합니다. 캐스케이드에서 이 둘은 다른 사건입니다 — 앞은
        "말할 게 없었다"이고 뒤는 "말할 게 있었는데 아무것도 안 나왔다"입니다. 뒤엣것은
        link 호출을 쓰고도 빈손인 것이라 비싼 실패이고, 합쳐 세면 안 보입니다.
        """
        return sum(
            1
            for cycle in self.cycles
            if cycle.result is not None and cycle.result.raw_delta_count == 0
        )

    @property
    def propositions(self) -> int:
        """detect 가 낸 명제 총수입니다.

        단일 호출 판에서는 `raw_delta_count` 가 모델이 낸 delta 수였습니다. 캐스케이드에서는
        명제 수입니다 — 판이 다른 숫자이므로 옛 회차와 직접 비교하지 않습니다.
        """
        return sum(
            cycle.result.raw_delta_count for cycle in self.cycles if cycle.result is not None
        )

    @property
    def batch_lines(self) -> list[int]:
        """cycle 마다 batch 에 몇 줄이 들어왔는지입니다. `max_batch_lines` 상한 검증용입니다."""
        return [len(cycle.snapshot.batch) for cycle in self.cycles]

    @property
    def dropped(self) -> int:
        return sum(len(cycle.result.drops) for cycle in self.cycles if cycle.result is not None)

    @property
    def emitted(self) -> int:
        return sum(len(cycle.result.deltas) for cycle in self.cycles if cycle.result is not None)


type Classify = Callable[[ClassificationSnapshot], Awaitable[ClassificationResult]]


async def replay_session(
    utterances: Sequence[Utterance],
    classify: Classify,
    *,
    tokenizer: TokenCodec,
    note_id: Tsid | None = None,
    new_id: Callable[[], Tsid] = new_tsid,
    monotonic: Callable[[], float] = time.perf_counter,
    token_threshold: int = 150,
    time_threshold_seconds: float = 15.0,
    poll_interval_seconds: float = 1.0,
    max_cycles: int = 2_000,
    max_ticks: int = 200_000,
) -> ReplayReport:
    note = note_id or new_id()
    committed = _commit(utterances, new_id)
    report = ReplayReport(note_id=note, utterances=len(committed))
    if not committed:
        return report

    ledger = ReferenceLedger(new_id=new_id)
    watermark = 0
    ended = False
    threshold = timedelta(seconds=time_threshold_seconds)
    poll = timedelta(seconds=poll_interval_seconds)
    now = committed[0].finalized_at
    last_arrival = committed[-1].finalized_at
    ticks = 0

    while watermark < len(committed) and len(report.cycles) < max_cycles:
        ticks += 1
        if ticks > max_ticks:
            report.ledger_violations.append(f"tick 상한 {max_ticks} 을 넘겨 중단했습니다")
            break
        arrived = tuple(
            item for item in committed if item.sequence > watermark and item.finalized_at <= now
        )
        page = SegmentPage(
            note_id=note,
            meeting_ended=ended,
            boundary_sequence=len(committed) if ended else None,
            segments=arrived,
        )
        selection = (
            select_batch(
                page,
                now=now,
                tokenizer=tokenizer,
                token_threshold=token_threshold,
                time_threshold=threshold,
            )
            if arrived
            else None
        )
        if selection is None:
            if ended:
                break
            if now >= last_arrival:
                ended = True  # 더 올 전사가 없으면 종료 경계로 꼬리를 흘려보냅니다.
            else:
                now += poll
            continue

        snapshot = _snapshot(
            note,
            committed,
            selection.segments,
            candidates=ledger.candidates,
            ended=ended,
        )
        cycle = Cycle(
            index=len(report.cycles),
            gate=selection.gate,
            from_sequence=selection.segments[0].sequence,
            to_sequence=selection.segments[-1].sequence,
            batch_tokens=sum(tokenizer.size_of(item.text) for item in selection.segments),
            candidates_before=len(snapshot.candidates),
            snapshot=snapshot,
        )
        started = monotonic()
        try:
            result = await classify(snapshot)
        except Exception as error:  # noqa: BLE001 — 한 cycle 실패가 세션을 끝내지 않습니다.
            elapsed = round((monotonic() - started) * 1000)
            report.cycles.append(
                replace(cycle, error=f"{type(error).__name__}: {error}", elapsed_ms=elapsed)
            )
        else:
            elapsed = round((monotonic() - started) * 1000)
            created: tuple[tuple[tuple[str, int], ...], ...] = ()
            applied = True
            try:
                created = ledger.apply(result.deltas)
            except LedgerViolationError as violation:
                applied = False
                report.ledger_violations.append(f"cycle {cycle.index}: {violation}")
            report.cycles.append(
                replace(
                    cycle,
                    result=result,
                    elapsed_ms=elapsed,
                    created=created,
                    applied=applied,
                )
            )
        watermark = selection.segments[-1].sequence

    report.final_candidates = ledger.candidates
    report.ordinals = ledger.ordinals
    return report


def _commit(
    utterances: Sequence[Utterance], new_id: Callable[[], Tsid]
) -> tuple[CommittedSegment, ...]:
    return tuple(
        CommittedSegment(
            segment_id=new_id(),
            sequence=index,
            text=utterance.text,
            finalized_at=_EPOCH + timedelta(milliseconds=utterance.finalized_after_ms),
        )
        for index, utterance in enumerate(utterances, start=1)
        if utterance.text
    )


def _snapshot(
    note_id: Tsid,
    committed: tuple[CommittedSegment, ...],
    batch: tuple[CommittedSegment, ...],
    *,
    candidates: tuple[CandidateHead, ...],
    ended: bool,
) -> ClassificationSnapshot:
    from_sequence = batch[0].sequence
    before = tuple(item for item in committed if item.sequence < from_sequence)[-_WINDOW_SEGMENTS:]
    max_sequence = len(committed)
    return ClassificationSnapshot(
        snapshot_key=_key(note_id, from_sequence, batch[-1].sequence, candidates),
        note_id=note_id,
        meeting_ended=ended,
        max_sequence=max_sequence,
        boundary_sequence=max_sequence if ended else None,
        from_sequence=from_sequence,
        to_sequence=batch[-1].sequence,
        context_from_sequence=before[0].sequence if before else None,
        batch=tuple(_segment(item) for item in batch),
        before_sequence=tuple(_segment(item) for item in before),
        candidates=candidates,
    )


def _segment(committed: CommittedSegment) -> TranscriptSegment:
    return TranscriptSegment(
        segment_id=committed.segment_id,
        sequence=committed.sequence,
        text=committed.text,
    )


def _key(
    note_id: Tsid, from_sequence: int, to_sequence: int, candidates: tuple[CandidateHead, ...]
) -> str:
    material = "|".join(
        (
            note_id.to_string(),
            str(from_sequence),
            str(to_sequence),
            *(f"{item.candidate_id.to_string()}:{item.revision}" for item in candidates),
        )
    )
    return hashlib.sha256(material.encode()).hexdigest()
