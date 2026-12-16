"""한 회의의 cycle 하나를 스냅숏 → 색인 → 분류 → 요청 쓰기 → 적용 → 기록 → 관계 신호 순서로 끝까지 돌립니다."""

import logging
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial

import anyio

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.dto.live.change import ChangeDto
from heymoa.application.dto.live.dispatch import ApplyResultDto, AttemptDto, LiveProgressDto
from heymoa.application.dto.live.result import ClassificationResultDto
from heymoa.application.dto.live.snapshot import LiveSnapshotDto
from heymoa.application.dto.live.utterance import UtteranceDto
from heymoa.application.dto.relations import EndpointChangeDto
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.errors import (
    LiveContractError,
    LiveRecoveryTransientError,
    LiveUnknownApplyResultError,
)
from heymoa.application.interfaces.live.judge import PropositionJudge
from heymoa.application.interfaces.live.payloads import ApplyRequestWriter
from heymoa.application.interfaces.live.progress import LiveProgressRepository
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.relations import RelationProgress
from heymoa.application.interfaces.search.proposal_index import ProposalIndexWriter
from heymoa.application.interfaces.search.transcript_units import (
    BatchUnitDto,
    TranscriptUnitRepository,
)
from heymoa.application.policies.judgement import JudgementPolicy
from heymoa.application.policies.runtime import LiveLanePolicy
from heymoa.application.services.live.cycle_record import record_cycle, record_failure
from heymoa.application.services.live.screening import screen_changes
from heymoa.application.services.live_dispatch.closing import RangeCloser
from heymoa.application.services.live_dispatch.outcomes import (
    INTERRUPTED,
    AttemptLog,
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
from heymoa.application.services.relations.endpoints import endpoint_changes, from_pending_record
from heymoa.application.services.run_claims import let_go
from heymoa.domain.value_objects.live_dispatch import ApplyStatus, AttemptStatus

__all__ = ["AttemptExecutor"]

_RUN_IN_PROGRESS = ApplyStatus.IN_PROGRESS.value

logger = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class _Classified:
    result: ClassificationResultDto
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
        units: TranscriptUnitRepository,
        index: ProposalIndexWriter,
        judge: PropositionJudge | None,
        judgement: JudgementPolicy,
        clock: Callable[[], datetime],
        monotonic: Callable[[], float],
        lane: LiveLanePolicy,
        endpoints: RelationProgress | None,
        context_lines: int,
        *,
        run_key_factory: Callable[[], Tsid],
    ) -> None:
        """Args:
        run_key_factory: 처리 불가로 닫는 run 의 열쇠를 만듭니다(`RangeCloser`).
        context_lines: 앞 맥락으로 볼 줄 수(`LiveContextPolicy.max_context_segments`)입니다.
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
        self._endpoints = endpoints
        self._context_lines = context_lines
        self._log = AttemptLog(repository, lane, clock)
        self._closer = RangeCloser(runs, writer, repository, self._log, lane, run_key_factory)

    async def execute_attempt(
        self,
        attempt: AttemptDto,
        expected: ExpectedSnapshot,
        timings: DispatchTimings,
    ) -> DispatchExecutionReport | None:
        """새 배치를 스냅샷부터 적용까지 돌립니다.

        Returns:
            시도 상태·lane 상태·실패 유형·선별 요약을 묶은 보고서입니다. 결과를 모르면 시도를
            열어 둔 채 `STARTED` 로 보고합니다. 그 회의에 이미 열린 시도가 있으면 `None` 입니다.
        """
        opened = self._monotonic()
        if not await self._repository.save_started_attempt(attempt):
            return None
        sent = False
        try:
            snapshot = await self._load_snapshot(attempt, expected, timings)
            classified = await self._screen(
                snapshot, await self._classify(attempt, snapshot, timings), timings
            )
            with timings.measure("payload_prepare_ms", self._monotonic):
                payload = await self._write_request(snapshot, classified.result)
            await self._save_pending_endpoints(attempt, classified.result.changes)
            with timings.measure("apply_ms", self._monotonic):
                sent = True
                result = await self._runs.apply_run(
                    attempt.note_id, run_key=attempt.run_key.to_string(), payload=payload
                )
            timings.until_applied_ms = max(0, round((self._monotonic() - opened) * 1000))
        except LiveUnknownApplyResultError as error:
            return DispatchExecutionReport(AttemptStatus.STARTED, error_type=_name(error))
        except Exception as error:  # noqa: BLE001
            return await self._fail(attempt, error)
        except anyio.get_cancelled_exc_class():
            if not sent:
                await let_go(partial(self._log.failed, attempt, INTERRUPTED), attempt.run_key)
            raise
        return await self._settle(attempt, snapshot, classified, result, timings)

    async def save_boundary(self, note_id: Tsid, boundary_sequence: int) -> LiveProgressDto:
        """회의 종료를 처음 봤을 때 경계를 저장하고 대기 칸을 당깁니다."""
        return await self._log.record_meeting_end(note_id, boundary_sequence)

    async def recover_attempt(
        self, attempt: AttemptDto, timings: DispatchTimings
    ) -> DispatchExecutionReport:
        """열린 채 남은 시도를 서버 결과로 닫습니다. 서버가 모르면 `INTERRUPTED` 로 닫습니다."""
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
            return DispatchExecutionReport(AttemptStatus.STARTED, error_type=_RUN_IN_PROGRESS)
        if result is None:
            return await self._fail(attempt, INTERRUPTED)
        unit_record_failure = None
        endpoint_record_failure = None
        if result.status.is_applied:
            with timings.measure("unit_record_ms", self._monotonic):
                unit_record_failure = await self._record_recovered_batch(attempt)
            endpoint_record_failure = await self._save_recovered_endpoints(attempt)
        status = await self._log.applied(attempt, result)
        report = DispatchExecutionReport(
            status,
            error_type=result.rejection,
            unit_record_error_type=unit_record_failure,
            endpoint_record_error_type=endpoint_record_failure,
        )
        return await self._closer.close_failed(attempt, report)

    async def _screen(
        self, snapshot: LiveSnapshotDto, classified: _Classified, timings: DispatchTimings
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

    async def _save_pending_endpoints(
        self, attempt: AttemptDto, changes: Sequence[ChangeDto]
    ) -> None:
        """apply 전에 끝점 변화를 열린 시도에 적어 둡니다. 실패해도 apply 는 그대로 보냅니다."""
        observed = endpoint_changes(changes)
        if self._endpoints is None or not observed:
            return
        try:
            await self._repository.save_pending_endpoints(attempt, observed)
        except Exception as error:  # noqa: BLE001
            logger.warning(
                "끝점 변화를 시도에 적지 못했습니다: note_id=%s error_type=%s",
                attempt.note_id,
                _name(error),
            )

    async def _save_recovered_endpoints(self, attempt: AttemptDto) -> str | None:
        """회수로 적용을 확인한 시도에 적어 둔 끝점 변화를 저장합니다.

        Returns:
            실패했거나 `unit_record_seconds` 를 넘겼으면 그 오류 종류, 아니면 `None` 입니다.
        """
        try:
            with anyio.fail_after(self._lane.unit_record_seconds):
                return await self._save_endpoint_changes(
                    attempt, from_pending_record(attempt.record)
                )
        except TimeoutError as error:
            return _name(error)

    async def _save_endpoint_changes(
        self, attempt: AttemptDto, observed: Sequence[EndpointChangeDto]
    ) -> str | None:
        """끝점 변화를 관계 진행에 적습니다.

        Returns:
            실패했으면 그 오류 종류, 아니면 `None` 입니다.
        """
        if self._endpoints is None or not observed:
            return None
        try:
            await self._endpoints.save_endpoint_changes(attempt, observed)
        except Exception as error:  # noqa: BLE001
            logger.warning(
                "끝점 변화 기록 실패: note_id=%s error_type=%s",
                attempt.note_id,
                type(error).__name__,
            )
            return type(error).__name__
        return None

    async def _settle(
        self,
        attempt: AttemptDto,
        snapshot: LiveSnapshotDto,
        classified: _Classified,
        result: ApplyResultDto,
        timings: DispatchTimings,
    ) -> DispatchExecutionReport:
        """적용된 배치를 단위로 남기고, 기존 명제를 바꾼 변경을 끝점 변화로 적은 뒤 시도를 닫습니다."""
        unit_record_failure = None
        endpoint_record_failure = None
        if result.status.is_applied:
            with timings.measure("unit_record_ms", self._monotonic):
                unit_record_failure = await self._record_batch(snapshot, attempt)
            endpoint_record_failure = await self._save_endpoint_changes(
                attempt, endpoint_changes(classified.result.changes)
            )
        status = await self._log.applied(attempt, result, classified.record)
        report = DispatchExecutionReport(
            status,
            error_type=result.rejection,
            unit_record_error_type=unit_record_failure,
            endpoint_record_error_type=endpoint_record_failure,
            cycle_record_error_type=classified.record_failure,
            index_error_type=classified.index_failure,
            screened_answers=classified.answers,
            screened_judge=classified.judged_out,
            judge_truncated=classified.judge_truncated,
            judge_error_type=classified.judge_error,
            shortlist=classified.shortlist,
        )
        return await self._closer.close_failed(attempt, report)

    async def _index_snapshot(self, snapshot: LiveSnapshotDto) -> str | None:
        """스냅숏의 명제를 색인에 넣습니다. 실패해도 cycle 은 계속 돕니다."""
        try:
            await self._index.upsert_all(snapshot.note_id, snapshot.proposals)
        except Exception as error:  # noqa: BLE001
            return _name(error)
        return None

    async def _fail(
        self, attempt: AttemptDto, error: BaseException | str
    ) -> DispatchExecutionReport:
        """시도를 실패로 닫고, 더 들어도 풀리지 않을 구간이면 처리 불가로 닫습니다."""
        return await self._closer.close_failed(
            attempt, await self._log.record_failure(attempt, error)
        )

    async def _load_snapshot(
        self, attempt: AttemptDto, expected: ExpectedSnapshot, timings: DispatchTimings
    ) -> LiveSnapshotDto:
        with timings.measure("snapshot_ms", self._monotonic):
            snapshot = await self._read_snapshot(attempt)
        validate_snapshot(attempt, snapshot, expected)
        if expected.boundary_sequence is None and snapshot.boundary_sequence is not None:
            await self._log.record_meeting_end(attempt.note_id, snapshot.boundary_sequence)
        return snapshot

    async def _read_snapshot(self, attempt: AttemptDto) -> LiveSnapshotDto:
        """스냅숏을 읽습니다. 앞 맥락은 남긴 줄로 채우고, 빠진 줄이 있으면 서버에 전부 묻습니다."""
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
    ) -> tuple[UtteranceDto, ...] | None:
        """남긴 줄이 구간을 빠짐없이 덮으면 그 줄을, 아니면 `None` 을 돌려줍니다."""
        if to_sequence < from_sequence:
            return ()
        try:
            lines = await self._units.find_lines(note_id, from_sequence, to_sequence)
        except Exception:  # noqa: BLE001
            return None
        if tuple(line.sequence for line in lines) != tuple(range(from_sequence, to_sequence + 1)):
            return None
        return lines

    async def _classify(
        self, attempt: AttemptDto, snapshot: LiveSnapshotDto, timings: DispatchTimings
    ) -> _Classified:
        with timings.measure("index_ms", self._monotonic):
            index_failure = await self._index_snapshot(snapshot)
        with timings.measure("model_ms", self._monotonic):
            result = await self._latest_result(snapshot, attempt.run_key.to_string())
        record, record_failure = _build_cycle_record(result)
        return _Classified(
            result, record, record_failure, _build_shortlist_report(result), index_failure
        )

    async def _latest_result(
        self, snapshot: LiveSnapshotDto, run_key: str
    ) -> ClassificationResultDto:
        """모델 마감 안에 나온 마지막 결과를 고릅니다. 정밀 판정이 마감에 끊기면 추출 결과를 씁니다.

        Raises:
            TimeoutError: 마감까지 결과가 하나도 나오지 않았을 때 올립니다.
        """
        latest: ClassificationResultDto | None = None
        with anyio.move_on_after(self._lane.model_timeout_seconds):
            async for result in self._classifier.stream_results(snapshot, run_key=run_key):
                latest = result
        if latest is None:
            raise TimeoutError
        return latest

    async def _write_request(
        self, snapshot: LiveSnapshotDto, result: ClassificationResultDto
    ) -> bytes:
        """요청 본문을 만듭니다. 여기서 깨지면 lane 을 세웁니다."""
        try:
            return await self._writer.write(snapshot, result)
        except Exception as error:
            raise LiveContractError("apply 요청을 만들지 못했습니다") from error

    async def _record_recovered_batch(self, attempt: AttemptDto) -> str | None:
        """회수로 적용을 확인한 구간을 server 에서 다시 읽어 표준 단위로 남깁니다.

        읽기와 기록에 각각 `unit_record_seconds` 상한을 겁니다.

        Returns:
            읽기나 기록이 실패했으면 그 예외 유형, 아니면 `None` 입니다.
        """
        try:
            with anyio.fail_after(self._lane.unit_record_seconds):
                snapshot = await self._runs.load_batch_snapshot(
                    attempt.note_id,
                    from_sequence=attempt.from_sequence,
                    to_sequence=attempt.to_sequence,
                )
        except Exception as error:  # noqa: BLE001
            return _name(error)
        return await self._record_batch(snapshot, attempt)

    async def _record_batch(self, snapshot: LiveSnapshotDto, attempt: AttemptDto) -> str | None:
        """적용된 구간을 표준 단위로 남깁니다. 실패해도 cycle 은 계속 돕니다.

        Returns:
            기록이 실패했으면 그 예외 유형, 아니면 `None` 입니다.
        """
        try:
            with anyio.fail_after(self._lane.unit_record_seconds, shield=True):
                recorded = await self._units.save_batch(
                    BatchUnitDto(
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
                logger.info(
                    "더 이상 배치 기록이 필요하지 않아 건너뜁니다: note_id=%s", attempt.note_id
                )
            return None
        except Exception as error:  # noqa: BLE001
            return _name(error)


def _build_cycle_record(result: ClassificationResultDto) -> tuple[dict[str, JsonValue], str | None]:
    """판정 결과로 주기 기록을 조립합니다. 조립이 실패해도 주기를 막지 않습니다.

    Returns:
        원장에 실을 문서와, 실패했으면 그 예외 종류입니다.
    """
    try:
        return record_cycle(result).model_dump(mode="json"), None
    except Exception as error:  # noqa: BLE001
        return record_failure(error).model_dump(), _name(error)


def _build_shortlist_report(result: ClassificationResultDto) -> ShortlistReport:
    counts = Counter(item.channel.value for item in result.model_input.proposals)
    return ShortlistReport(
        size=len(result.model_input.proposals),
        unindexed=result.model_input.unindexed,
        channels=tuple(sorted(counts.items())),
    )


def _name(error: BaseException | str) -> str:
    return type(error).__name__ if isinstance(error, BaseException) else error
