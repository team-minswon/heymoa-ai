"""실제 회의 전사를 운영 lane 코드(`LiveDispatchService`) 그대로 재생합니다.

`session.py` 는 게이트와 분류기만 부릅니다. 여기는 그 사이의 시도 로그·실패 재처리·색인
순서까지 운영과 같은 코드로 돌고, 서버 자리에만 벤치마크 원장을 둡니다. 도착은 시각을
흉내 냅니다 — tick 마다 `poll_interval_seconds` 만큼 시계를 밀고, 그 시각까지 확정된 발화만
page 에 담습니다.

    uv run python -m tests.replay.lane --arm B30 < sessions.jsonl > lane.jsonl
"""

import argparse
import asyncio
import collections
import json
import math
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Protocol

from benchmarks.live.ledger import LedgerConflictError
from heymoa.application.dto.live import ClassificationResultDto, LiveSnapshotDto
from heymoa.application.dto.live.dispatch import (
    ApplyResultDto,
    LiveProgressDto,
    MeetingDiscoveryDto,
)
from heymoa.application.dto.live.proposal import ProposalDto
from heymoa.application.dto.live.segments import CommittedSegmentDto, SegmentPageDto
from heymoa.application.dto.live.utterance import UtteranceDto as LiveLine
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.judge import PropositionJudge
from heymoa.application.interfaces.live.payloads import ApplyRequestWriter
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.live.source import LiveSource
from heymoa.application.interfaces.proposal_index import EmbeddingFillDto, ProposalIndexWriter
from heymoa.application.interfaces.transcript_units import BatchUnitDto, TranscriptUnitRepository
from heymoa.application.policies.judgement import JudgementPolicy
from heymoa.application.policies.runtime import BatchGatePolicy
from heymoa.application.services.live_dispatch import LiveDispatchService
from heymoa.application.services.live_dispatch.live_index_service import LiveIndexService
from heymoa.application.services.relations.live_relation_service import LiveRelationService
from heymoa.application.services.relations.stage import RelationStage
from heymoa.domain.value_objects.live_dispatch import ApplyStatus
from heymoa.infrastructure.agent.live.relations.graph import LangGraphRelationFlow
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.policies.loading import load_policies
from tests.doubles.live_progress import FakeLiveProgresses
from tests.doubles.ports import Deleted
from tests.replay.cli import _ARMS, FakeClassifier, LiveUsage, _live_classifier
from tests.replay.ledger import ReplayLedger
from tests.replay.session import _EPOCH, _WINDOW_SEGMENTS, Utterance, _segment

__all__ = ["CycleRecorder", "LaneReplay", "replay_through_lane"]

_MAX_TICKS = 200_000


@dataclass(slots=True)
class _Meeting:
    """시뮬레이션 시각과 도착한 전사입니다. 서버 자리의 대역 셋이 이것을 같이 봅니다."""

    note_id: Tsid
    committed: tuple[CommittedSegmentDto, ...]
    now: datetime
    ended: bool = False

    @property
    def arrived(self) -> tuple[CommittedSegmentDto, ...]:
        return tuple(item for item in self.committed if item.finalized_at <= self.now)

    @property
    def boundary(self) -> int | None:
        return len(self.committed) if self.ended else None


class _Source(LiveSource):
    def __init__(self, meeting: _Meeting) -> None:
        self._meeting = meeting

    async def discover_meetings(
        self, following: tuple[Tsid, ...] = ()
    ) -> tuple[MeetingDiscoveryDto, ...]:
        meeting = self._meeting
        top = len(meeting.committed) if meeting.ended else len(meeting.arrived)
        return (MeetingDiscoveryDto(meeting.note_id, meeting.ended, top, meeting.boundary),)

    async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPageDto:
        meeting = self._meeting
        segments = tuple(item for item in meeting.arrived if item.sequence > after_sequence)[:500]
        return SegmentPageDto(note_id, meeting.ended, meeting.boundary, segments)


class _Writer(ApplyRequestWriter):
    """요청 본문 대신 결과를 쥐고, 본문 자리에 그 열쇠만 넣습니다."""

    def __init__(self) -> None:
        self.pending: dict[str, tuple[int, ClassificationResultDto]] = {}

    async def write(self, snapshot: LiveSnapshotDto, result: ClassificationResultDto) -> bytes:
        token = new_tsid().to_string()
        self.pending[token] = (snapshot.from_sequence, result)
        return token.encode()


class CycleRecorder(Protocol):
    """서버 자리가 apply 를 받을 때 그 cycle 을 적습니다. 조건끼리 맞대는 재생이 씁니다."""

    def record(
        self, snapshot: LiveSnapshotDto, result: ClassificationResultDto, closed: ApplyResultDto
    ) -> None: ...


class _Runs(LiveRuns):
    """서버 자리입니다. 스냅숏은 원장에서 만들고, apply 는 서버와 같은 모양으로 닫습니다."""

    def __init__(
        self,
        meeting: _Meeting,
        ledger: ReplayLedger,
        writer: _Writer,
        recorder: CycleRecorder | None,
    ) -> None:
        self._meeting = meeting
        self._ledger = ledger
        self._writer = writer
        self._recorder = recorder
        self._runs: dict[str, ApplyResultDto] = {}
        self.context_lines = 0
        """서버 자리가 앞 맥락으로 내준 전사 줄 수입니다. 조회를 줄였는지 이것으로 잽니다."""
        self.batch_snapshots = 0

    async def load_snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> LiveSnapshotDto:
        snapshot = await self._snapshot(note_id, from_sequence, to_sequence)
        self.context_lines += len(snapshot.window)
        return snapshot

    async def _snapshot(
        self, note_id: Tsid, from_sequence: int, to_sequence: int
    ) -> LiveSnapshotDto:
        committed = self._meeting.committed
        before = tuple(item for item in committed if item.sequence < from_sequence)
        before = before[-_WINDOW_SEGMENTS:]
        batch = tuple(item for item in committed if from_sequence <= item.sequence <= to_sequence)
        top = len(committed)
        return LiveSnapshotDto(
            note_id=note_id,
            meeting_ended=self._meeting.ended,
            max_sequence=top,
            boundary_sequence=self._meeting.boundary,
            from_sequence=from_sequence,
            to_sequence=to_sequence,
            context_from_sequence=before[0].sequence if before else None,
            window=tuple(_segment(item) for item in before),
            batch=tuple(_segment(item) for item in batch),
            proposals=self._ledger.open_candidates,
        )

    async def load_batch_snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> LiveSnapshotDto:
        self.batch_snapshots += 1
        snapshot = await self._snapshot(note_id, from_sequence, to_sequence)
        return replace(snapshot, window=(), context_from_sequence=None)

    async def apply_run(self, note_id: Tsid, *, run_key: str, payload: bytes) -> ApplyResultDto:
        from_sequence, result = self._writer.pending.pop(payload.decode())
        before = await self._snapshot(note_id, from_sequence, from_sequence)
        try:
            self._ledger.apply(result.changes, from_sequence=from_sequence)
        except LedgerConflictError as violation:
            closed = ApplyResultDto(ApplyStatus.REJECTED_INVALID, f"LEDGER_CONFLICT: {violation}")
        else:
            empty = not result.changes and bool(result.drops)
            closed = ApplyResultDto(ApplyStatus.REJECTED_OUTPUT if empty else ApplyStatus.APPLIED)
        self._runs[run_key] = closed
        if self._recorder is not None:
            self._recorder.record(before, result, closed)
        return closed

    async def recover_run(self, note_id: Tsid, *, run_key: str) -> ApplyResultDto | None:
        return self._runs.get(run_key)


class _Mirrored(ContextClassifier):
    """재생 색인에 스냅숏을 비춘 뒤 운영 분류기를 부릅니다."""

    def __init__(self, live: Any, index: Any) -> None:
        self._live = live
        self._index = index

    async def classify(self, snapshot: LiveSnapshotDto, *, run_key: str) -> ClassificationResultDto:
        result = await self._live.classify(self._index.mirror(snapshot), run_key=run_key)
        assert isinstance(result, ClassificationResultDto)
        return result


class _Fake(ContextClassifier):
    def __init__(self, fake: FakeClassifier) -> None:
        self._fake = fake

    async def classify(self, snapshot: LiveSnapshotDto, *, run_key: str) -> ClassificationResultDto:
        return await self._fake(snapshot)


class _NoUnits(TranscriptUnitRepository):
    async def save_batch(self, unit: BatchUnitDto) -> bool:
        return True

    async def find_lines(
        self, note_id: Tsid, from_sequence: int, to_sequence: int
    ) -> tuple[LiveLine, ...]:
        return ()


class _NoIndex(ProposalIndexWriter):
    async def upsert_all(self, note_id: Tsid, proposals: Sequence[ProposalDto]) -> None:
        return None

    async def update_embeddings(self, note_id: Tsid, limit: int) -> EmbeddingFillDto:
        return EmbeddingFillDto(0, pending=False)

    async def find_unembedded_notes(self, limit: int) -> tuple[Tsid, ...]:
        return ()


@dataclass(slots=True)
class LaneReplay:
    """회의 하나를 lane 으로 돌린 결과입니다."""

    session: str
    utterances: int
    note_id: Tsid | None = None
    cycles: int = 0
    statuses: collections.Counter[str] = field(default_factory=collections.Counter)
    errors: collections.Counter[str] = field(default_factory=collections.Counter)
    delivery: collections.Counter[str] = field(default_factory=collections.Counter)
    cycle_ms: list[int] = field(default_factory=list)
    model_ms: list[int] = field(default_factory=list)
    batch_wait_ms: list[int] = field(default_factory=list)
    """배치가 게이트를 기다린 시간입니다. 재생 시계 기준이라 운영의 발화 간격을 그대로 따릅니다."""
    perceived_ms: list[int] = field(default_factory=list)
    """배치 대기(재생 시계)에 시도를 연 뒤 적용까지(실제 시계)를 더한 체감 지연입니다."""
    proposals: int = 0
    open_proposals: int = 0
    batch_lines: list[int] = field(default_factory=list)
    ticks: int = 0
    complete: bool = False
    final_progress: LiveProgressDto | None = None
    final: list[dict[str, Any]] = field(default_factory=list)
    """마지막 원장의 명제입니다(닫힌 것 포함)."""
    screened_answers: int = 0
    screened_judge: int = 0
    judge_truncated: int = 0
    judge_errors: int = 0
    context_lines: int = 0
    """서버 자리가 앞 맥락으로 내준 줄 수입니다."""
    batch_snapshots: int = 0
    """앞 맥락 없이 읽은 스냅숏 수입니다."""

    def to_json(self) -> dict[str, Any]:
        return {
            "session": self.session,
            "utterances": self.utterances,
            "cycles": self.cycles,
            "statuses": dict(self.statuses),
            "errors": dict(self.errors),
            "delivery": dict(self.delivery),
            "cycleMsSamples": self.cycle_ms,
            "modelMsSamples": self.model_ms,
            "batchWaitMsSamples": self.batch_wait_ms,
            "perceivedMsSamples": self.perceived_ms,
            "proposals": self.proposals,
            "openProposals": self.open_proposals,
            "batchLines": self.batch_lines,
            "ticks": self.ticks,
            "complete": self.complete,
            "screenedAnswers": self.screened_answers,
            "screenedJudge": self.screened_judge,
            "judgeTruncated": self.judge_truncated,
            "judgeErrors": self.judge_errors,
            "contextLines": self.context_lines,
            "batchSnapshots": self.batch_snapshots,
        }


async def replay_through_lane(
    session: str,
    utterances: Sequence[Utterance],
    classifier: ContextClassifier,
    *,
    token_threshold: int,
    time_threshold_seconds: float,
    quiet_seconds: float | None = None,
    index: ProposalIndexWriter | None = None,
    units: TranscriptUnitRepository | None = None,
    judge: PropositionJudge | None = None,
    judgement: JudgementPolicy | None = None,
    relations: RelationStage | None = None,
    recorder: CycleRecorder | None = None,
) -> LaneReplay:
    """회의 하나를 lane 으로 돌립니다. 안 준 자리는 대역(색인 없음·판정 없음·관계 없음)입니다."""
    note_id = new_tsid()
    committed = tuple(
        CommittedSegmentDto(
            new_tsid(), index, item.text, _EPOCH + timedelta(milliseconds=item.finalized_after_ms)
        )
        for index, item in enumerate((u for u in utterances if u.text), start=1)
    )
    report = LaneReplay(session, len(committed), note_id)
    if not committed:
        return report
    meeting = _Meeting(note_id, committed, committed[0].finalized_at)
    ledger = ReplayLedger(note_id)
    writer = _Writer()
    repository = FakeLiveProgresses()
    lane = load_policies().lane
    runs = _Runs(meeting, ledger, writer, recorder)
    # 자리를 열지 않아 관계 흐름은 cycle 의 신호 자리에서 끝까지 돕니다. 재생이 한 cycle 씩 세므로 그렇게 둡니다.
    flow = (
        None
        if relations is None
        else LiveRelationService(
            LangGraphRelationFlow(
                relations,
                judge_seconds=lane.relation_timeout_seconds,
                ledger_seconds=lane.relation_ledger_seconds,
                max_concurrency=lane.relation_max_concurrency,
            ),
            runs,
            repository,
            repository,
            notes_per_tick=lane.relation_notes_per_tick,
            lease_seconds=lane.relation_lease_seconds,
            backoff_seconds=lane.relation_backoff_seconds,
            backoff_max_seconds=lane.relation_backoff_max_seconds,
            retry_window_seconds=lane.relation_retry_window_seconds,
            failure_limit=lane.delivery_limit,
        )
    )
    service = LiveDispatchService(
        _Source(meeting),
        runs,
        classifier,
        writer,
        repository,
        TiktokenCodec(),
        units or _NoUnits(),
        index or _NoIndex(),
        judge=judge,
        judgement=judgement or load_policies().live.judge,
        deleted_notes=Deleted(),
        relations=flow,
        clock=lambda: meeting.now,
        monotonic=time.perf_counter,
        lane=lane,
        gate=BatchGatePolicy(
            token_threshold=token_threshold,
            time_threshold_seconds=time_threshold_seconds,
            quiet_seconds=quiet_seconds,
        ),
        max_concurrency=1,
        context_lines=load_policies().live.max_context_segments,
    )
    poll = timedelta(seconds=lane.poll_interval_seconds)
    # 운영처럼 색인 작업은 cycle 밖에서 제 주기로 돕니다. 색인 대역이면 할 일이 없습니다.
    indexer = (
        LiveIndexService(
            runs,
            repository,
            index,
            lane=lane,
            deleted_notes=Deleted(),
        )
        if index is not None
        else None
    )
    index_every = timedelta(seconds=lane.index_interval_seconds)
    indexed_at = meeting.now - index_every
    last_arrival = committed[-1].finalized_at
    while report.ticks < _MAX_TICKS:
        report.ticks += 1
        repository.now = meeting.now
        tick = await service.tick()
        if indexer is not None and meeting.now - indexed_at >= index_every:
            await indexer.tick()
            indexed_at = meeting.now
            if flow is not None:
                # 운영의 폴링처럼 색인이 아는 열린 명제 중 판정 안 받은 것을 잇습니다.
                repository.indexed_open[note_id] = {
                    item.id.to_string() for item in ledger.open_candidates
                }
                await flow.tick()
        for note in tick.notes:
            if note.run_key is None:
                continue
            report.cycles += 1
            report.statuses[str(note.attempt_status)] += 1
            if note.error_type:
                report.errors[note.error_type] += 1
            if note.delivery:
                report.delivery[str(note.delivery)] += 1
            if note.timings.total_ms is not None:
                report.cycle_ms.append(note.timings.total_ms)
            if note.timings.model_ms is not None:
                report.model_ms.append(note.timings.model_ms)
            if note.timings.batch_wait_ms is not None:
                report.batch_wait_ms.append(note.timings.batch_wait_ms)
            if note.timings.perceived_ms is not None:
                report.perceived_ms.append(note.timings.perceived_ms)
            report.screened_answers += note.screened_answers
            report.screened_judge += note.screened_judge
            report.judge_truncated += note.judge_truncated
            report.judge_errors += int(note.judge_error_type is not None)
            if note.from_sequence is not None and note.to_sequence is not None:
                report.batch_lines.append(note.to_sequence - note.from_sequence + 1)
        progress = repository.progress.get(note_id)
        waiting = any(item.next_attempt_at is not None for item in repository.log if item.failure)
        if (
            progress is not None
            and progress.boundary_sequence is not None
            and progress.watermark_sequence == progress.boundary_sequence
            and repository.open_attempt(note_id) is None
            and not waiting
        ):
            report.complete = True
            break
        # cycle 은 회의당 하나라 그것이 도는 동안 온 발화는 다음 배치로 모입니다. 운영처럼 처리가 끝난 뒤
        # 첫 폴링 경계까지 시계를 밉니다.
        busy = timedelta(milliseconds=max((n.timings.total_ms or 0 for n in tick.notes), default=0))
        meeting.now += poll * max(1, math.ceil(busy / poll))
        meeting.ended = meeting.ended or meeting.now > last_arrival
    report.final_progress = repository.progress.get(note_id)
    report.final = [
        {
            "id": p.id.to_string(),
            "kind": p.kind.value,
            "content": p.content,
            "closed": p.closed,
            "revision": p.revision,
        }
        for p in ledger.candidates
    ]
    report.proposals = len(ledger.candidates)
    report.open_proposals = len(ledger.open_candidates)
    report.context_lines = runs.context_lines
    report.batch_snapshots = runs.batch_snapshots
    return report


async def _run(arm: str, kind: str, limit: int | None, concurrency: int) -> None:
    token_threshold, time_threshold = _ARMS[arm]
    payloads = [json.loads(line) for line in sys.stdin if line.strip()]
    if limit is not None:
        payloads = payloads[:limit]
    usage = LiveUsage()
    live, _, index = (
        _live_classifier(usage, None, True, None, None) if kind == "live" else (None, None, None)
    )
    gate = asyncio.Semaphore(concurrency)

    async def one(payload: dict[str, Any]) -> dict[str, Any]:
        async with gate:
            classifier: ContextClassifier = (
                _Mirrored(live, index) if kind == "live" else _Fake(FakeClassifier())
            )
            report = await replay_through_lane(
                payload["session"],
                [
                    Utterance(item["text"], int(item["finalized_after_ms"]))
                    for item in payload["utterances"]
                ],
                classifier,
                token_threshold=token_threshold,
                time_threshold_seconds=time_threshold,
            )
            return {"arm": arm, "classifier": kind, **report.to_json()}

    for done in asyncio.as_completed([one(payload) for payload in payloads]):
        print(json.dumps(await done, ensure_ascii=False, sort_keys=True), flush=True)
    if kind == "live":
        totals = {
            call: {
                "calls": item.calls,
                "errors": item.errors,
                "inputTokens": item.input_tokens,
                "outputTokens": item.output_tokens,
                "cacheReadTokens": item.cache_read_tokens,
            }
            for call, item in usage.by_call.items()
        }
        print(json.dumps({"record": "usage", "arm": arm, "byCall": totals}), flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--arm", choices=sorted(_ARMS), default="B30")
    parser.add_argument("--classifier", choices=("fake", "live"), default="fake")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--concurrency", type=int, default=3)
    args = parser.parse_args()
    asyncio.run(_run(args.arm, args.classifier, args.limit, args.concurrency))


if __name__ == "__main__":
    main()
