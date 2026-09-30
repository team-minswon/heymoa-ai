"""한 회의의 cycle 하나를 끝까지 돌립니다 — 스냅숏 → 색인 → 분류 → 요청 쓰기 → 적용 → 기록 → 임베딩.

**쪼개는 선(250줄)을 넘겼는데 안 쪼갭니다.** 스냅숏부터 색인까지가 한 시도의 순서이고,
단계마다의 부가 기록(전사 단위·관계·색인)이 그 순서의 끝에 붙어 있어 가르면 순서가 파일 둘에
걸쳐 읽힙니다. 부가 기록 하나가 자기 이유로 바뀌기 시작하면 그때 가릅니다.

색인은 cycle 이 직접 씁니다. 서버 스냅숏이 명제의 정본이라 cycle 머리에서 그것을 넣고,
회의의 마지막 배치 뒤에는 한 번 더 읽어 마지막 명제까지 넣습니다. 따로 도는 피드 루프는 없습니다.

마감은 모델 호출에만 겁니다. 쓰기는 끝까지 갑니다. 프로세스가 도중에 죽으면 시도가
`STARTED` 로 남고, 다음 tick 이 서버에 결과를 되물어 닫습니다.
"""

import logging
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial

import anyio

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.dto.live.dispatch import ApplyResult, Attempt, LiveProgress
from heymoa.application.dto.live.result import ClassificationResult
from heymoa.application.dto.live.snapshot import LiveSnapshot
from heymoa.application.dto.live.utterance import Utterance
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveRecoveryTransientError,
    LiveSnapshotStoppedError,
    LiveUnknownApplyResultError,
)
from heymoa.application.interfaces.live.judge import PropositionJudge
from heymoa.application.interfaces.live.payloads import ApplyRequestWriter
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.proposal_index import ProposalIndex
from heymoa.application.interfaces.transcript_units import BatchUnit, TranscriptUnits
from heymoa.application.policies.judgement import JudgementPolicy
from heymoa.application.policies.runtime import LiveLanePolicy
from heymoa.application.services.live.cycle_record import record_cycle, record_failure
from heymoa.application.services.live.screening import screen_changes
from heymoa.application.services.live_dispatch.outcomes import (
    INTERRUPTED,
    AttemptLog,
    lane_status_for,
)
from heymoa.application.services.live_dispatch.reports import (
    DispatchExecutionReport,
    DispatchTimings,
    ShortlistReport,
)
from heymoa.application.services.live_dispatch.validation import (
    ExpectedSnapshot,
    validate_snapshot,
)
from heymoa.application.services.relations.live import build_relation_cycle
from heymoa.application.services.relations.stage import RelationCounts, RelationStage
from heymoa.application.services.run_leases import let_go
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus

__all__ = ["AttemptExecutor"]

_RUN_IN_PROGRESS = ApplyStatus.IN_PROGRESS.value

logger = logging.getLogger(__name__)

_LANE_BLOCKS = (LiveAuthError, LiveSnapshotStoppedError, LiveContractError)
"""재시도로 안 풀리는 실패입니다. 시도는 `FAILED` 로 닫고 lane 은 `lane_status_for` 자리에 섭니다."""


@dataclass(frozen=True, slots=True)
class _Classified:
    result: ClassificationResult
    record: dict[str, JsonValue]
    record_failure: str | None
    shortlist: ShortlistReport
    index_failure: str | None
    answers: int = 0
    judged_out: int = 0
    judge_truncated: int = 0
    judge_error: str | None = None


class AttemptExecutor:
    def __init__(
        self,
        runs: LiveRuns,
        classifier: ContextClassifier,
        writer: ApplyRequestWriter,
        repository: LiveProgressRepository,
        units: TranscriptUnits,
        index: ProposalIndex,
        judge: PropositionJudge | None,
        judgement: JudgementPolicy,
        clock: Callable[[], datetime],
        monotonic: Callable[[], float],
        lane: LiveLanePolicy,
        relations: RelationStage | None,
        context_lines: int,
    ) -> None:
        """Args:
        context_lines: 앞 맥락으로 볼 줄 수(`LiveContextPolicy.max_context_segments`).
            남긴 줄로 이만큼을 빠짐없이 채우면 서버에 앞 맥락을 묻지 않습니다.
        """
        self._runs = runs
        self._classifier = classifier
        self._writer = writer
        self._repository = repository
        self._units = units
        self._index = index
        self._judge = judge
        self._judgement = judgement
        self._monotonic = monotonic
        self._lane = lane
        self._relations = relations
        self._context_lines = context_lines
        self._log = AttemptLog(repository, lane, clock)

    async def execute_attempt(
        self,
        attempt: Attempt,
        expected: ExpectedSnapshot,
        timings: DispatchTimings,
        *,
        judged: frozenset[str],
    ) -> DispatchExecutionReport | None:
        """새 배치를 스냅샷부터 적용까지 돌립니다.

        Args:
            judged: 관계 판정을 이미 받은 명제입니다(`LiveProgress.relation_judged`).

        Returns:
            시도 상태·lane 상태·실패 유형·선별 요약을 묶은 보고서. 결과 불명이면 시도를
            열어 둔 채 `STARTED` 로 보고하고 다음 tick 이 서버에 되묻습니다. 그 회의에 이미
            열린 시도가 있으면(다른 태스크가 처리 중) 아무것도 안 하고 `None` 입니다.
        """
        opened = self._monotonic()
        if not await self._repository.save_started(attempt):
            return None
        sent = False
        try:
            snapshot = await self._load_snapshot(attempt, expected, timings)
            classified = await self._screen(
                snapshot, await self._classify(attempt, snapshot, timings), timings
            )
            with timings.measure("payload_prepare_ms", self._monotonic):
                payload = await self._write_request(snapshot, classified.result)
            with timings.measure("apply_ms", self._monotonic):
                sent = True
                result = await self._runs.apply_run(
                    attempt.note_id, run_key=attempt.run_key.to_string(), payload=payload
                )
            timings.until_applied_ms = max(0, round((self._monotonic() - opened) * 1000))
        except LiveUnknownApplyResultError as error:
            return DispatchExecutionReport(AttemptStatus.STARTED, error_type=_name(error))
        except Exception as error:  # noqa: BLE001 — 사유를 로그에 남기고 다시 듭니다
            return await self._fail(attempt, error)
        except anyio.get_cancelled_exc_class():
            # 종료로 끊겼습니다. 서버가 모르는 run 이면 닫아 두어야 다음 프로세스가 stale 을 안 기다립니다.
            # 보낸 뒤면 결과를 몰라 열어 두고 회수가 서버에 되묻습니다.
            if not sent:
                await let_go(partial(self._log.failed, attempt, INTERRUPTED), attempt.run_key)
            raise
        return await self._settle(attempt, snapshot, classified, result, timings, judged)

    async def save_boundary(self, note_id: Tsid, boundary_sequence: int) -> LiveProgress:
        """회의 종료를 처음 본 자리입니다. 경계를 저장하고 대기 칸을 당깁니다(`AttemptLog`)."""
        return await self._log.record_meeting_end(note_id, boundary_sequence)

    async def recover_attempt(
        self, attempt: Attempt, timings: DispatchTimings
    ) -> DispatchExecutionReport:
        """열린 채 남은 시도를 서버 결과로 닫습니다. 서버가 모르면 `INTERRUPTED` 로 닫고
        다음 tick 이 같은 구간을 새 시도로 듭니다."""
        try:
            with timings.measure("recovery_ms", self._monotonic):
                result = await self._runs.recover_run(
                    attempt.note_id, run_key=attempt.run_key.to_string()
                )
        except LiveRecoveryTransientError as error:
            return DispatchExecutionReport(AttemptStatus.STARTED, error_type=_name(error))
        except Exception as error:  # noqa: BLE001
            return await self._fail(attempt, error)
        if result is not None and result.status is ApplyStatus.IN_PROGRESS:
            # 서버가 이 run 을 아직 처리 중입니다. 새 run 으로 같은 구간을 들면 두 번 반영됩니다.
            return DispatchExecutionReport(AttemptStatus.STARTED, error_type=_RUN_IN_PROGRESS)
        if result is None:
            return await self._fail(attempt, INTERRUPTED)
        status = await self._log.applied(attempt, result)
        return DispatchExecutionReport(status, error_type=_rejection(result))

    async def _screen(
        self, snapshot: LiveSnapshot, classified: _Classified, timings: DispatchTimings
    ) -> _Classified:
        """답변 규칙과 판정자로 새 명제를 거릅니다. 점수와 버린 수는 주기 기록에 남깁니다."""
        with timings.measure("judge_ms", self._monotonic):
            screened = await screen_changes(
                snapshot, classified.result, self._judge, self._judgement
            )
        screening: dict[str, JsonValue] = {
            "answers": screened.answers,
            "judgedOut": screened.judged_out,
            "judgeTruncated": screened.judge_truncated,
            "scores": {str(key): value for key, value in screened.scores.items()},
            "judgeError": screened.judge_error,
        }
        record: dict[str, JsonValue] = {**classified.record, "screening": screening}
        return replace(
            classified,
            result=screened.result,
            record=record,
            answers=screened.answers,
            judged_out=screened.judged_out,
            judge_truncated=screened.judge_truncated,
            judge_error=screened.judge_error,
        )

    async def _settle(
        self,
        attempt: Attempt,
        snapshot: LiveSnapshot,
        classified: _Classified,
        result: ApplyResult,
        timings: DispatchTimings,
        judged: frozenset[str],
    ) -> DispatchExecutionReport:
        """적용된 배치의 부가 기록을 마친 **뒤에** 시도를 닫습니다.

        열린 시도가 겹침 막이라, 먼저 닫으면 다른 태스크가 다음 시도를 열어 같은 회의의 관계를 겹쳐
        묻습니다. 부가 기록 도중 죽으면 시도가 열린 채 남고, 회수가 서버 결과로 닫습니다 — 그 배치의
        관계는 판정받은 것으로 안 적혀 다음 cycle 의 도착으로 다시 듭니다.
        """
        unit_record_failure = relation_failure = relations = None
        if result.status.is_applied:
            with timings.measure("unit_record_ms", self._monotonic):
                unit_record_failure = await self._record_batch(snapshot, attempt)
            relations, relation_failure = await self._run_relations(
                snapshot, classified.result, judged
            )
        status = await self._log.applied(attempt, result, classified.record)
        return DispatchExecutionReport(
            status,
            error_type=_rejection(result),
            unit_record_error_type=unit_record_failure,
            cycle_record_error_type=classified.record_failure,
            index_error_type=classified.index_failure,
            relation_error_type=relation_failure,
            relations=relations,
            screened_answers=classified.answers,
            screened_judge=classified.judged_out,
            judge_truncated=classified.judge_truncated,
            judge_error_type=classified.judge_error,
            shortlist=classified.shortlist,
        )

    async def _index_snapshot(self, snapshot: LiveSnapshot) -> str | None:
        """스냅숏의 명제를 색인에 넣습니다. **실패해도 cycle 은 돕니다** — 선별의 한 축이 빌 뿐입니다."""
        try:
            await self._index.upsert_proposals(snapshot.note_id, snapshot.proposals)
        except Exception as error:  # noqa: BLE001
            return _name(error)
        return None

    async def _fail(self, attempt: Attempt, error: BaseException | str) -> DispatchExecutionReport:
        """시도를 먼저 닫고 lane 을 세웁니다. 사이에서 죽어도 열린 시도가 막힌 lane 에 안 남습니다 —
        lane 이 서기 전이면 다음 tick 이 같은 실패를 만나 다시 세웁니다."""
        lane_status = lane_status_for(error) if isinstance(error, _LANE_BLOCKS) else None
        status = await self._log.failed(attempt, error)
        if lane_status is not None:
            await self._log.block_lane(attempt.note_id, lane_status, error)
        return DispatchExecutionReport(
            status,
            lane_status,
            error_type=_name(error),
        )

    async def _load_snapshot(
        self, attempt: Attempt, expected: ExpectedSnapshot, timings: DispatchTimings
    ) -> LiveSnapshot:
        with timings.measure("snapshot_ms", self._monotonic):
            snapshot = await self._read_snapshot(attempt)
        validate_snapshot(attempt, snapshot, expected)
        if expected.boundary_sequence is None and snapshot.boundary_sequence is not None:
            await self._log.record_meeting_end(attempt.note_id, snapshot.boundary_sequence)
        return snapshot

    async def _read_snapshot(self, attempt: Attempt) -> LiveSnapshot:
        """앞 맥락은 남긴 줄로 채우고 서버에는 배치와 명제만 묻습니다. 빠진 줄이 있으면 서버에 다 묻습니다."""
        start = max(1, attempt.from_sequence - self._context_lines)
        window = await self._stored_window(attempt.note_id, start, attempt.from_sequence - 1)
        if window is None:
            return await self._runs.load_snapshot(
                attempt.note_id,
                from_sequence=attempt.from_sequence,
                to_sequence=attempt.to_sequence,
            )
        snapshot = await self._runs.load_batch_snapshot(
            attempt.note_id,
            from_sequence=attempt.from_sequence,
            to_sequence=attempt.to_sequence,
        )
        return replace(snapshot, window=window, context_from_sequence=start if window else None)

    async def _stored_window(
        self, note_id: Tsid, from_sequence: int, to_sequence: int
    ) -> tuple[Utterance, ...] | None:
        """남긴 줄이 구간을 빠짐없이 덮으면 그 줄을, 아니면 `None` 을 돌려줍니다."""
        if to_sequence < from_sequence:
            return ()
        try:
            lines = await self._units.load_lines(note_id, from_sequence, to_sequence)
        except Exception:  # noqa: BLE001 — 남긴 줄을 못 읽으면 서버에 묻습니다
            return None
        if tuple(line.sequence for line in lines) != tuple(range(from_sequence, to_sequence + 1)):
            return None
        return lines

    async def _classify(
        self, attempt: Attempt, snapshot: LiveSnapshot, timings: DispatchTimings
    ) -> _Classified:
        with timings.measure("index_ms", self._monotonic):
            index_failure = await self._index_snapshot(snapshot)
        with (
            timings.measure("model_ms", self._monotonic),
            anyio.fail_after(self._lane.model_timeout_seconds),
        ):
            result = await self._classifier.classify(snapshot, run_key=attempt.run_key.to_string())
        record, record_failure = _build_cycle_record(result)
        return _Classified(
            result, record, record_failure, _build_shortlist_report(result), index_failure
        )

    async def _write_request(self, snapshot: LiveSnapshot, result: ClassificationResult) -> bytes:
        """요청 본문을 만듭니다. 여기서 깨지는 것은 우리 계약이라 lane 을 세웁니다."""
        try:
            return await self._writer.write(snapshot, result)
        except Exception as error:
            raise LiveContractError("apply 요청을 만들지 못했습니다") from error

    async def _run_relations(
        self, snapshot: LiveSnapshot, result: ClassificationResult, judged: frozenset[str]
    ) -> tuple[RelationCounts | None, str | None]:
        """관계 단계를 돌립니다. **실패해도 cycle 은 계속 돕니다** — 원장 적용은 이미 끝났습니다.

        판정에는 `relation_timeout_seconds` 만 쓰고, 남은 도착은 다음 cycle 이 잇습니다. 끝난
        회의는 이을 cycle 이 없어 색인 작업(`LiveIndexService`)이 잇습니다. 이력 쓰기는 마감 없이
        끝까지 갑니다.

        Returns:
            관계 단계가 한 일의 수와, 실패했으면 그 예외 유형. 본문이 섞일 수 있어 메시지와
            스택은 남기지 않습니다.
        """
        if self._relations is None:
            return None, None
        try:
            with anyio.fail_after(
                self._lane.relation_timeout_seconds + self._lane.relation_ledger_seconds,
                shield=True,
            ):
                cycle = await build_relation_cycle(
                    snapshot, judged, result.changes, self._relations
                )
                if cycle is None:
                    return None, None
                outcome = await self._relations.run(
                    cycle, judging_seconds=self._lane.relation_timeout_seconds
                )
        except Exception as error:  # noqa: BLE001
            return None, _name(error)
        return outcome.counts, None

    async def _record_batch(self, snapshot: LiveSnapshot, attempt: Attempt) -> str | None:
        """적용된 구간을 표준 단위로 남깁니다. **실패해도 cycle 은 계속 돕니다.**

        회의가 끝난 뒤 이 행들이 chunk 커터를 대신합니다. 기록은 부가물이라 실패해도 apply
        결과가 그대로 서고, 지표(`unit_record_error_type`)에만 남습니다.

        Returns:
            기록이 실패했으면 그 예외 유형, 아니면 `None`.
        """
        try:
            with anyio.fail_after(self._lane.unit_record_seconds, shield=True):
                recorded = await self._units.record_batch(
                    BatchUnit(
                        note_id=attempt.note_id,
                        run_key=attempt.run_key.to_string(),
                        from_sequence=attempt.from_sequence,
                        to_sequence=attempt.to_sequence,
                        segments=snapshot.batch,
                        start_ms=min(
                            (
                                utterance.started_at_ms
                                for utterance in snapshot.batch
                                if utterance.started_at_ms is not None
                            ),
                            default=0,
                        ),
                    )
                )
            if not recorded:
                # 분석 Job 이 그 회의를 이미 조각으로 갈아치웠습니다. 정상 경합이라 실패로 안 셉니다.
                logger.info(
                    "분석 색인이 정본이라 배치 기록을 건너뜁니다: note_id=%s", attempt.note_id
                )
            return None
        except Exception as error:  # noqa: BLE001 — 기록의 TimeoutError 도 같이 접습니다
            return _name(error)


def _build_cycle_record(result: ClassificationResult) -> tuple[dict[str, JsonValue], str | None]:
    """주기 기록은 관측이라 조립이 실패해도 주기를 막지 않습니다.

    Returns:
        원장에 실을 문서와, 실패했으면 그 예외 종류.
    """
    try:
        return record_cycle(result).model_dump(mode="json"), None
    except Exception as error:  # noqa: BLE001
        return record_failure(error).model_dump(), _name(error)


def _build_shortlist_report(result: ClassificationResult) -> ShortlistReport:
    counts = Counter(item.channel.value for item in result.model_input.proposals)
    return ShortlistReport(
        size=len(result.model_input.proposals),
        unindexed=result.model_input.unindexed,
        channels=tuple(sorted(counts.items())),
    )


def _rejection(result: ApplyResult) -> str | None:
    """서버가 닫은 모양입니다. 「적용 0」(`REJECTED_OUTPUT`)도 처리지만 지표에는 그 이름을 남깁니다."""
    if result.status is ApplyStatus.REJECTED_OUTPUT:
        return result.status.value
    if result.status.is_applied:
        return None
    return result.failure or result.status.value


def _name(error: BaseException | str) -> str:
    return type(error).__name__ if isinstance(error, BaseException) else error
