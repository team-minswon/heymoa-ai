"""`MeetingExecution` — 준비 대기와 실행 소유권의 순서."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager

import pytest
from tests.doubles.ports import idle_indexing

from heymoa.application.dto.meeting_analysis.input import MeetingInput
from heymoa.application.dto.meeting_analysis.job import MeetingAnalysisJob, MeetingAnalysisRequest
from heymoa.application.dto.meeting_analysis.result import (
    AnalysisRegion,
    RegionFailure,
    RegionResult,
    RegionSuccess,
)
from heymoa.application.dto.meeting_analysis.run import (
    ArchivedRegion,
    MeetingRun,
    MeetingRunStatus,
)
from heymoa.application.dto.project_knowledge import KnowledgeReader
from heymoa.application.identifiers.tsid import Tsid, new_tsid
from heymoa.application.interfaces.locking import SingleFlight
from heymoa.application.policies.callback import CallbackTarget
from heymoa.application.services.meeting_execution import MeetingExecution

REGIONS = frozenset({AnalysisRegion.RELATIONS, AnalysisRegion.EVALUATION})


class MemoryRuns:
    """보관소 대역입니다. 상태 전이는 실제와 같이 `MeetingRun` 이 합니다."""

    def __init__(self) -> None:
        self.rows: dict[Tsid, MeetingRun] = {}

    async def accept(self, job: MeetingAnalysisJob) -> MeetingRun:
        for run in self.rows.values():
            if run.request_id == job.request_id:
                return run
        run = MeetingRun(
            job.request_id,
            job.run_id,
            job.input_version,
            job.requested,
            job.callback.url,
            b"snapshot",
            MeetingRunStatus.ACCEPTED,
            None,
            (),
            job.inputs.note_id,
            job.inputs.project_id,
        )
        self.rows[run.run_id] = run
        return run

    async def load(self, run_id: Tsid) -> MeetingRun | None:
        return self.rows.get(run_id)

    async def start(self, run_id: Tsid, owner: Tsid) -> MeetingRun:
        return self._put(self.rows[run_id].start(owner))

    async def save_region(
        self,
        run_id: Tsid,
        owner: Tsid,
        region: AnalysisRegion,
        result: RegionSuccess[RegionResult] | RegionFailure,
    ) -> MeetingRun:
        archived = (
            ArchivedRegion(region, None, None, result)
            if isinstance(result, RegionFailure)
            else ArchivedRegion(region, result.version, b"{}", None)
        )
        return self._put(self.rows[run_id].record_region(owner, archived))

    async def interrupt(self, run_id: Tsid, expected_owner: Tsid) -> MeetingRun:
        return self._put(self.rows[run_id].interrupt(expected_owner))

    async def restart(self, run_id: Tsid, expected_owner: Tsid) -> MeetingRun:
        return self._put(self.rows[run_id].restart(expected_owner))

    async def release(self, run_id: Tsid, expected_owner: Tsid) -> MeetingRun:
        return self._put(self.rows[run_id].release(expected_owner))

    def _put(self, run: MeetingRun) -> MeetingRun:
        self.rows[run.run_id] = run
        return run


class Generation:
    """준비를 볼 때 보관된 실행의 상태와 소유자를 적습니다."""

    def __init__(self, runs: MemoryRuns) -> None:
        self.runs = runs
        self.seen: list[tuple[MeetingRunStatus, Tsid | None]] = []
        self.generated: list[Tsid] = []

    async def find_failure(self, job: MeetingAnalysisJob) -> RegionFailure | None:
        self.seen.extend((run.status, run.owner) for run in self.runs.rows.values())
        return None

    async def generate_regions(
        self, job: MeetingAnalysisJob, failure: RegionFailure | None
    ) -> AsyncGenerator[tuple[AnalysisRegion, RegionSuccess[RegionResult] | RegionFailure]]:
        self.generated.append(job.run_id)
        for region in sorted(job.requested):
            yield region, RegionFailure("FAILED", "실패했습니다.")


class Notifier:
    def __init__(self) -> None:
        self.runs: list[MeetingRun] = []

    async def notify(self, run: MeetingRun, target: CallbackTarget) -> None:
        self.runs.append(run)


class Open(SingleFlight):
    @asynccontextmanager
    async def claim(self, key: str) -> AsyncGenerator[bool]:
        yield True


def _service(runs: MemoryRuns, generation: Generation) -> MeetingExecution:
    return MeetingExecution(
        runs,
        Open(),
        generation,
        Notifier(),
        identifier_factory=new_tsid,
        input_version_factory=lambda inputs: "input-1",
        indexing=idle_indexing(),
        indexing_timeout_seconds=1.0,
    )


@pytest.fixture
def request_body(meeting: MeetingInput) -> MeetingAnalysisRequest:
    return MeetingAnalysisRequest(
        new_tsid(),
        meeting,
        REGIONS,
        CallbackTarget("https://server.test/callback", None),
        KnowledgeReader(Tsid(1), Tsid(2)),
    )


async def test_준비를_기다리는_동안에는_실행_소유자를_세우지_않습니다(
    request_body: MeetingAnalysisRequest,
) -> None:
    runs = MemoryRuns()
    generation = Generation(runs)

    await _service(runs, generation).execute(request_body)

    assert generation.seen == [(MeetingRunStatus.ACCEPTED, None)]
