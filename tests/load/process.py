"""부하 실험의 태스크 하나입니다. 운영 조립과 같은 풀·몫·상한으로 `LiveDispatchService` 를 돌립니다.

    DATABASE_URL=... uv run python -m tests.load.process --sessions s.json --started <iso> \\
        --seconds 300 --index 0 --out <폴더> [--relations]

실행기(`tests.load.run`)가 부릅니다. 초마다 `proc<i>.csv` 에 풀·tick 수를, cycle 마다
`proc<i>-cycles.jsonl` 에 한 줄을, 끝나면 `proc<i>-db.json` 에 쿼리 자리별 DB 시간과 풀 대기를 씁니다.
`--relations` 는 `LIVE_RELATIONS_ENABLED=true` 조립과 같습니다 — 관계 흐름을 세우고 게이트를
`gate_with_relations` 로 고릅니다. 색인 작업(`live_index`)도 같은 조립으로 같이 돕니다.
관측 자리들은 이 실행만 쓰므로 한 파일에 둡니다.
"""

import argparse
import asyncio
import collections
import csv
import json
import logging
import random
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import IO, Any

import httpx
from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.live_dispatch import LiveDispatchService
from heymoa.application.services.live_dispatch.indexing import IndexTickReport, LiveIndexService
from heymoa.application.services.live_dispatch.reports import (
    DispatchNoteReport,
    DispatchTickReport,
)
from heymoa.application.services.relations.flow import LiveRelationService, RelationTickReport
from heymoa.application.services.relations.stage import RelationStage
from heymoa.domain.value_objects.live_dispatch import AttemptStatus
from heymoa.infrastructure.agent.live.relations.graph import LangGraphRelationFlow
from heymoa.infrastructure.config.settings import DatabaseSettings
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.persistence.deleted_notes import PgDeletedNotes
from heymoa.infrastructure.persistence.engine import create_engine, create_session_factory
from heymoa.infrastructure.persistence.live import PgLiveProgressRepository
from heymoa.infrastructure.persistence.search import PgProposalIndex, PgTranscriptUnits
from heymoa.infrastructure.policies.loading import Policies, load_policies
from heymoa.infrastructure.server.relation_ledger import HttpRelationLedger
from heymoa.infrastructure.workers.live_dispatch import LiveDispatchWorker
from heymoa.infrastructure.workers.live_index import LiveIndexWorker
from heymoa.infrastructure.workers.live_relations import LiveRelationWorker
from tests.load.server import (
    LoadClassifier,
    LoadJudge,
    LoadRelationEvents,
    LoadRelationJudge,
    LoadServer,
    LoadVectors,
)
from tests.load.sessions import Session

__all__ = ["read_sessions", "write_sessions"]

_UTTERANCE_TOKENS = 30
_UTTERANCE_SOURCE = (
    "이번 분기 출시 일정은 다음 주 화요일까지 확정하고 담당자는 디자인 검토를 마친 뒤 " * 8
)
_TIMEOUT = "TimeoutError"
"""풀 대기 시한을 넘긴 `sqlalchemy.exc.TimeoutError` 가 회의 격리에 남기는 이름입니다."""


def write_sessions(path: Path, sessions: list[Session]) -> None:
    path.write_text(
        json.dumps([[s.note_id.number, list(s.offsets), s.ends_at] for s in sessions]),
        encoding="utf-8",
    )


def read_sessions(path: Path) -> list[Session]:
    return [
        Session(Tsid(number), tuple(offsets), ends_at)
        for number, offsets, ends_at in json.loads(path.read_text(encoding="utf-8"))
    ]


@dataclass(slots=True)
class _Second:
    ticks: int = 0
    cycles: int = 0
    processed: int = 0
    lock_missed: int = 0
    timeouts: int = 0
    errors: int = 0


@dataclass(slots=True)
class _Recorder:
    """worker 의 관측 자리입니다. tick 보고를 초 단위로 접고 cycle 을 한 줄씩 남깁니다."""

    cycles: IO[str]
    second: _Second = field(default_factory=_Second)
    error_types: collections.Counter[str] = field(default_factory=collections.Counter)

    def report_tick(self, report: DispatchTickReport) -> None:
        self.second.ticks += 1
        for note in report.notes:
            self._report_note(note)

    def report_failure(self, error: BaseException) -> None:
        self._count_error(type(error).__name__)

    def _report_note(self, note: DispatchNoteReport) -> None:
        self.second.lock_missed += int(note.lock_missed)
        if note.error_type is not None:
            self._count_error(note.error_type)
        if note.run_key is None:
            return
        self.second.cycles += 1
        self.second.processed += int(note.attempt_status is AttemptStatus.PROCESSED)
        timings = note.timings
        felt = (
            None
            if timings.batch_wait_ms is None or timings.until_applied_ms is None
            else timings.batch_wait_ms + timings.until_applied_ms
        )
        row = {
            "note": note.note_id.number,
            "t": time.time(),
            "status": str(note.attempt_status),
            "totalMs": timings.total_ms,
            "feltMs": felt,
            "error": note.error_type,
        }
        self.cycles.write(json.dumps(row) + "\n")

    def _count_error(self, error_type: str) -> None:
        self.second.errors += 1
        self.second.timeouts += int(error_type == _TIMEOUT)
        self.error_types[error_type] += 1


@dataclass(slots=True)
class _IndexRecorder:
    """색인 작업의 관측 자리입니다. 끝난 회의를 몇 개 색인했나를 셉니다."""

    ticks: int = 0
    indexed: int = 0
    failures: collections.Counter[str] = field(default_factory=collections.Counter)

    def report_tick(self, report: IndexTickReport) -> None:
        self.ticks += 1
        self.indexed += report.indexed_notes
        for failure in report.failures:
            self.failures[str(failure.error_type)] += 1

    def report_failure(self, error: BaseException) -> None:
        self.failures[type(error).__name__] += 1


@dataclass(slots=True)
class _RelationRecorder:
    """관계 흐름의 관측 자리입니다. 판정한 도착과 건너뛰거나 합친 흐름, 실패를 셉니다."""

    runs: int = 0
    judged: int = 0
    skipped: int = 0
    coalesced: int = 0
    failures: collections.Counter[str] = field(default_factory=collections.Counter)

    def report_tick(self, report: RelationTickReport) -> None:
        self.skipped += report.skipped
        self.coalesced += report.coalesced
        if report.find_error_type is not None:
            self.failures[report.find_error_type] += 1
        for run in report.runs:
            self.runs += 1
            self.judged += 0 if run.counts is None else run.counts.judged
            if run.error_type is not None:
                self.failures[run.error_type] += 1

    def report_failure(self, error: BaseException) -> None:
        self.failures[type(error).__name__] += 1


_STATEMENT_PLACES = (
    ("pending", re.compile(r"union", re.S)),
    (
        "state",
        re.compile(r"from live_context_progress left outer join live_context_attempts", re.S),
    ),
    ("deliveries", re.compile(r"^select count\(\*\).*live_context_attempts", re.S)),
    ("attempt_start", re.compile(r"^insert into live_context_attempts", re.S)),
    (
        "attempt_close",
        re.compile(r"live_context_attempts.*for update|^update live_context_attempts", re.S),
    ),
    ("relation_judged", re.compile(r"relation_judged", re.S)),
    ("progress_write", re.compile(r"^(insert into|update) live_context_progress", re.S)),
    ("lines_read", re.compile(r"^select .*from transcript_units", re.S)),
    ("batch_record", re.compile(r"^(insert into|update|delete from) transcript_units", re.S)),
    (
        "index_upsert",
        re.compile(
            r"^(insert into|update) candidate_index|^select .*candidate_index.*revision", re.S
        ),
    ),
    ("shortlist", re.compile(r"candidate_index|transcript_units", re.S)),
)
"""쿼리를 cycle 의 어느 자리가 냈나를 문장 모양으로 가릅니다. 앞에서부터 처음 맞는 자리입니다."""


def _place_of(statement: str) -> str:
    text = " ".join(statement.lower().split())
    return next((name for name, pattern in _STATEMENT_PLACES if pattern.search(text)), "other")


class _DbClock:
    """쿼리 자리별 DB 시간과 풀에서 연결을 받기까지 기다린 시간을 잽니다."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.by_place: dict[str, list[float]] = collections.defaultdict(list)
        self.pool_waits: list[float] = []
        self.others: collections.Counter[str] = collections.Counter()
        self.open_conflicts = 0
        """시도를 열려다 그 회의에 이미 열린 시도가 있어 아무것도 안 넣은 수입니다."""
        sync = engine.sync_engine
        event.listen(sync, "before_cursor_execute", self._before)
        event.listen(sync, "after_cursor_execute", self._after)
        pool: Any = sync.pool
        do_get = pool._do_get

        def timed_get() -> Any:
            started = time.perf_counter()
            try:
                return do_get()
            finally:
                self.pool_waits.append((time.perf_counter() - started) * 1000)

        pool._do_get = timed_get

    def _before(self, conn: Any, cursor: Any, statement: str, *_: Any) -> None:
        conn.info.setdefault("load_started", []).append(time.perf_counter())

    def _after(self, conn: Any, cursor: Any, statement: str, *_: Any) -> None:
        elapsed = (time.perf_counter() - conn.info["load_started"].pop()) * 1000
        place = _place_of(statement)
        self.by_place[place].append(elapsed)
        if place == "attempt_start" and cursor.rowcount == 0:
            self.open_conflicts += 1
        if place == "other":
            self.others[" ".join(statement.split())[:80]] += 1

    def summary(self) -> dict[str, Any]:
        return {
            "places": {
                place: {
                    "count": len(values),
                    "totalMs": round(sum(values), 1),
                    "p95Ms": round(sorted(values)[int(0.95 * (len(values) - 1))], 2),
                }
                for place, values in sorted(self.by_place.items())
            },
            "poolWaitMs": _spread(self.pool_waits),
            "openConflicts": self.open_conflicts,
            "others": dict(self.others.most_common(10)),
        }


def _spread(values: list[float]) -> dict[str, float]:
    if not values:
        return {}
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "p50": round(ordered[len(ordered) // 2], 2),
        "p95": round(ordered[int(0.95 * (len(ordered) - 1))], 2),
        "p99": round(ordered[int(0.99 * (len(ordered) - 1))], 2),
        "max": round(ordered[-1], 2),
    }


class _PoolGauge:
    """이 태스크의 일반 풀에서 빌려 간 연결 수와 그 초의 최고치입니다."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.now = 0
        self.peak = 0
        event.listen(engine.sync_engine, "checkout", self._checkout)
        event.listen(engine.sync_engine, "checkin", self._checkin)

    def _checkout(self, *_: object) -> None:
        self.now += 1
        self.peak = max(self.peak, self.now)

    def _checkin(self, *_: object) -> None:
        self.now -= 1

    def take_peak(self) -> int:
        peak, self.peak = self.peak, self.now
        return peak


def _relations(
    policies: Policies,
    progress: PgLiveProgressRepository,
    index: PgProposalIndex,
    events: LoadRelationEvents,
    rng: random.Random,
    server: LoadServer,
) -> LiveRelationService:
    """`container/live_lanes.py` 의 관계 흐름과 같은 조립입니다. 판정과 이력 서버만 대역입니다."""
    client = httpx.AsyncClient(transport=httpx.MockTransport(events), base_url="http://server")
    stage = RelationStage(
        HttpRelationLedger(client),
        progress,
        LoadRelationJudge(rng),
        policies.relations,
        index,
        policies.live.retrieval,
    )
    lane = policies.lane
    return LiveRelationService(
        LangGraphRelationFlow(
            stage,
            judge_seconds=lane.relation_timeout_seconds,
            ledger_seconds=lane.relation_ledger_seconds,
            max_concurrency=lane.relation_max_concurrency,
        ),
        server,
        progress,
        notes_per_tick=lane.relation_notes_per_tick,
    )


def _service(
    engine: AsyncEngine,
    server: LoadServer,
    rng: random.Random,
    events: LoadRelationEvents | None,
) -> tuple[LiveDispatchService, LoadClassifier, LiveRelationService | None]:
    """`container/live_lanes.py` 의 `live_dispatch` 와 같은 조립입니다. 서버·모델 자리만 대역입니다."""
    policies = load_policies()
    lane = policies.lane
    session_factory = create_session_factory(engine)
    vectors = LoadVectors()
    index = PgProposalIndex(session_factory, vectors, policies.indexing.revival_batches)
    classifier = LoadClassifier(index, vectors, rng)
    progress = PgLiveProgressRepository(session_factory)
    relations = (
        None if events is None else _relations(policies, progress, index, events, rng, server)
    )
    service = LiveDispatchService(
        server,
        server,
        classifier,
        server.writer,
        PgLiveProgressRepository(session_factory),
        TiktokenCodec(),
        PgTranscriptUnits(session_factory),
        index,
        judge=LoadJudge(),
        judgement=policies.live.judge,
        deleted_notes=PgDeletedNotes(session_factory),
        lane=lane,
        # `LIVE_RELATIONS_ENABLED` 로 게이트를 고르는 조립과 같습니다.
        gate=lane.gate if events is None else lane.gate_with_relations,
        max_concurrency=lane.max_concurrency,
        context_lines=policies.live.max_context_segments,
        relations=relations,
    )
    return service, classifier, relations


def _index_worker(
    engine: AsyncEngine, server: LoadServer, recorder: _IndexRecorder
) -> LiveIndexWorker:
    """`container/live_lanes.py` 의 `live_index` 와 같은 조립입니다."""
    policies = load_policies()
    session_factory = create_session_factory(engine)
    progress = PgLiveProgressRepository(session_factory)
    index = PgProposalIndex(session_factory, LoadVectors(), policies.indexing.revival_batches)
    service = LiveIndexService(
        server,
        progress,
        index,
        lane=policies.lane,
        deleted_notes=PgDeletedNotes(session_factory),
    )
    return LiveIndexWorker(service, recorder, interval_seconds=policies.lane.index_interval_seconds)


async def _sample(recorder: _Recorder, gauge: _PoolGauge, out: IO[str], started: float) -> None:
    writer = csv.writer(out)
    writer.writerow(
        [
            "t",
            "pool_now",
            "pool_peak",
            "ticks",
            "cycles",
            "processed",
            "lock_missed",
            "timeouts",
            "errors",
        ]
    )
    while True:
        await asyncio.sleep(1)
        second, recorder.second = recorder.second, _Second()
        writer.writerow(
            [
                round(time.time() - started, 1),
                gauge.now,
                gauge.take_peak(),
                second.ticks,
                second.cycles,
                second.processed,
                second.lock_missed,
                second.timeouts,
                second.errors,
            ]
        )
        out.flush()


async def _run(args: argparse.Namespace) -> None:
    started = datetime.fromisoformat(args.started)
    text, _ = TiktokenCodec().longest_suffix(_UTTERANCE_SOURCE, _UTTERANCE_TOKENS)
    server = LoadServer(read_sessions(args.sessions), started, text)
    policies = load_policies()
    engine = create_engine(DatabaseSettings().url, DatabaseSettings(), policies.database)
    gauge = _PoolGauge(engine)
    clock = _DbClock(engine)
    events = LoadRelationEvents() if args.relations else None
    indexing = _IndexRecorder()
    relating = _RelationRecorder()
    out = Path(args.out)
    with (
        (out / f"proc{args.index}.csv").open("w", encoding="utf-8") as seconds,
        (out / f"proc{args.index}-cycles.jsonl").open("w", encoding="utf-8") as cycles,
    ):
        recorder = _Recorder(cycles)
        rng = random.Random(args.index)
        service, classifier, relations = _service(engine, server, rng, events)
        worker = LiveDispatchWorker(
            service,
            recorder,
            interval_seconds=policies.lane.poll_interval_seconds,
        )
        index_worker = _index_worker(engine, server, indexing)
        tasks = [
            *(
                []
                if relations is None
                else [
                    asyncio.create_task(
                        LiveRelationWorker(
                            relations,
                            relating,
                            interval_seconds=policies.lane.relation_poll_seconds,
                        ).run()
                    )
                ]
            ),
            asyncio.create_task(worker.run()),
            asyncio.create_task(index_worker.run()),
            asyncio.create_task(_sample(recorder, gauge, seconds, started.timestamp())),
        ]
        await asyncio.sleep(max(0.0, started.timestamp() + args.seconds - time.time()))
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    (out / f"proc{args.index}-errors.json").write_text(
        json.dumps(dict(recorder.error_types)), encoding="utf-8"
    )
    db = {
        **clock.summary(),
        "index": {
            "ticks": indexing.ticks,
            "indexed": indexing.indexed,
            "failures": dict(indexing.failures),
        },
        "relations": {
            "runs": relating.runs,
            "judged": relating.judged,
            "skipped": relating.skipped,
            "coalesced": relating.coalesced,
            "failures": dict(relating.failures),
        },
        "modelCalls": classifier.asked,
        "relationEvents": None
        if events is None
        else {"fullReads": events.gets, "appends": events.posts},
    }
    (out / f"proc{args.index}-db.json").write_text(json.dumps(db, indent=2), encoding="utf-8")
    await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sessions", type=Path, required=True)
    parser.add_argument("--started", required=True)
    parser.add_argument("--seconds", type=float, required=True)
    parser.add_argument("--index", type=int, required=True)
    parser.add_argument("--out", required=True)
    parser.add_argument("--relations", action="store_true")
    logging.basicConfig(level=logging.WARNING)
    asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    main()
