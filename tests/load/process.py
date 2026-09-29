"""부하 실험의 태스크 하나입니다. 운영 조립과 같은 풀·몫·상한으로 `LiveDispatchService` 를 돌립니다.

    DATABASE_URL=... uv run python -m tests.load.process --sessions s.json --started <iso> \\
        --seconds 300 --index 0 --out <폴더>

실행기(`tests.load.run`)가 부릅니다. 초마다 `proc<i>.csv` 에 풀·tick 수를, cycle 마다
`proc<i>-cycles.jsonl` 에 한 줄을 씁니다. 관측 자리 셋은 이 실행만 쓰므로 한 파일에 둡니다.
"""

import argparse
import asyncio
import collections
import csv
import json
import logging
import random
import time
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import IO

from sqlalchemy import event
from sqlalchemy.ext.asyncio import AsyncEngine

from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.services.live_dispatch import LiveDispatchService
from heymoa.application.services.live_dispatch.reports import (
    DispatchNoteReport,
    DispatchTickReport,
)
from heymoa.domain.value_objects.live_dispatch import AttemptStatus
from heymoa.infrastructure.config.settings import DatabaseSettings
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from heymoa.infrastructure.persistence.deleted_notes import PgDeletedNotes
from heymoa.infrastructure.persistence.engine import create_engine, create_session_factory
from heymoa.infrastructure.persistence.live import PgLiveProgressRepository
from heymoa.infrastructure.persistence.locks import PgSingleFlight
from heymoa.infrastructure.persistence.search import PgProposalIndex, PgTranscriptUnits
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.workers.live_dispatch import LiveDispatchWorker
from tests.load.server import LoadClassifier, LoadJudge, LoadServer, LoadVectors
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
        json.dumps([[s.note_id.number, list(s.offsets)] for s in sessions]), encoding="utf-8"
    )


def read_sessions(path: Path) -> list[Session]:
    return [
        Session(Tsid(number), tuple(offsets))
        for number, offsets in json.loads(path.read_text(encoding="utf-8"))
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
        row = {
            "note": note.note_id.number,
            "t": time.time(),
            "status": str(note.attempt_status),
            "totalMs": note.timings.total_ms,
            "error": note.error_type,
        }
        self.cycles.write(json.dumps(row) + "\n")

    def _count_error(self, error_type: str) -> None:
        self.second.errors += 1
        self.second.timeouts += int(error_type == _TIMEOUT)
        self.error_types[error_type] += 1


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


def _service(engine: AsyncEngine, server: LoadServer, rng: random.Random) -> LiveDispatchService:
    """`container/lanes.py` 의 `live_dispatch` 와 같은 조립입니다. 서버·모델 자리만 대역입니다."""
    policies = load_policies()
    lane = policies.lane
    session_factory = create_session_factory(engine)
    vectors = LoadVectors()
    index = PgProposalIndex(session_factory, vectors, policies.indexing.revival_batches)
    return LiveDispatchService(
        server,
        server,
        LoadClassifier(index, vectors, rng),
        server.writer,
        PgLiveProgressRepository(session_factory),
        TiktokenCodec(),
        PgSingleFlight(engine),
        PgTranscriptUnits(session_factory),
        index,
        judge=LoadJudge(),
        judgement=policies.live.judge,
        deleted_notes=PgDeletedNotes(session_factory),
        lane=lane,
        # 관계는 끈 배포 조건입니다(`LIVE_RELATIONS_ENABLED` 기본값).
        gate=lane.gate,
        max_concurrency=lane.max_concurrency,
        context_lines=policies.live.max_context_segments,
    )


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
    out = Path(args.out)
    with (
        (out / f"proc{args.index}.csv").open("w", encoding="utf-8") as seconds,
        (out / f"proc{args.index}-cycles.jsonl").open("w", encoding="utf-8") as cycles,
    ):
        recorder = _Recorder(cycles)
        worker = LiveDispatchWorker(
            _service(engine, server, random.Random(args.index)),
            recorder,
            interval_seconds=policies.lane.poll_interval_seconds,
        )
        tasks = [
            asyncio.create_task(worker.run()),
            asyncio.create_task(_sample(recorder, gauge, seconds, started.timestamp())),
        ]
        await asyncio.sleep(max(0.0, started.timestamp() + args.seconds - time.time()))
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
    (out / f"proc{args.index}-errors.json").write_text(
        json.dumps(dict(recorder.error_types)), encoding="utf-8"
    )
    await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sessions", type=Path, required=True)
    parser.add_argument("--started", required=True)
    parser.add_argument("--seconds", type=float, required=True)
    parser.add_argument("--index", type=int, required=True)
    parser.add_argument("--out", required=True)
    logging.basicConfig(level=logging.WARNING)
    asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    main()
