from collections.abc import Mapping

import httpx

from heymoa.application.dto.live.dispatch import (
    ApplyResult,
    MeetingDiscovery,
)
from heymoa.application.dto.live.segments import SegmentPage
from heymoa.application.dto.live_context import ClassificationSnapshot
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.errors import (
    LiveContextError,
    LiveContractError,
    LiveRecoveryTransientError,
    LiveRetryableError,
    LiveSnapshotStoppedError,
    LiveUnknownApplyResultError,
)
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.live.source import LiveSource
from heymoa.domain.value_objects.live_dispatch import ApplyStatus
from heymoa.infrastructure.server.live_mapping import (
    parse_wire_tsid,
    to_committed_segment,
    to_snapshot,
    to_wire_tsid,
    validate_boundary,
)
from heymoa.infrastructure.server.live_responses import (
    failure_message,
    read_success,
    require_error_code,
    terminal_result,
    to_wire_run_id,
)
from heymoa.infrastructure.server.schemas.envelope import SuccessResponse
from heymoa.infrastructure.server.schemas.live import (
    DiscoveryBody,
    RunBody,
    SegmentsBody,
    SnapshotBody,
)
from heymoa.infrastructure.server.schemas.wire import INT64_MAX

__all__ = ["HttpLiveClient"]

type ErrorCodes = Mapping[int, frozenset[str]]
_READ_ERROR_CODES: ErrorCodes = {
    400: frozenset({"BAD_REQUEST"}),
    401: frozenset({"UNAUTHORIZED"}),
}
_APPLY_ERROR_CODES: ErrorCodes = {
    **_READ_ERROR_CODES,
    404: frozenset({"NOTE_NOT_FOUND"}),
    # 같은 runId 를 다른 노트로 부른 것입니다. lane 을 세우는 것은 같지만, **여기 없으면
    # 진단이 "계약과 다릅니다" 로 나갑니다** — 계약에 있는 코드라서, 보는 사람이 없는
    # 서버 위반을 찾으러 갑니다.
    409: frozenset({"CONTEXT_RUN_KEY_NOTE_MISMATCH"}),
}
_RECOVER_ERROR_CODES: ErrorCodes = {
    **_READ_ERROR_CODES,
    # 회수도 같은 runId 를 다른 노트로 부르면 409 입니다. PUT 과 같은 코드입니다.
    409: frozenset({"CONTEXT_RUN_KEY_NOTE_MISMATCH"}),
}
_REJECTED_STATUSES = frozenset({ApplyStatus.REJECTED_INVALID})
"""apply(PUT) 의 거절은 200 본문이 아니라 422 로 옵니다. 200 에 이 status 가 실리면 계약이
바뀐 것입니다. 회수(GET) 는 다릅니다 — APP-549 부터 200 에 실어 옵니다."""


class HttpLiveClient(LiveSource, LiveRuns):
    def __init__(self, client: httpx.AsyncClient, max_context_segments: int) -> None:
        self._client = client
        self._max_context_segments = max_context_segments
        """snapshot 요청에 실을 이전 전사의 개수입니다. 넓게 주면 shortlist 와 렌더 입력이
        실제 배포보다 넓어져서, 같은 값으로 재지 않으면 평가가 거짓이 됩니다."""

    async def discover_meetings(self) -> tuple[MeetingDiscovery, ...]:
        path = "/internal/v1/notes/transcript-cursors"
        response = await self._get(path, params=None, failure_type=LiveRetryableError)
        body = read_success(
            response, path, SuccessResponse[DiscoveryBody], LiveRetryableError, _READ_ERROR_CODES
        ).data
        discoveries: list[MeetingDiscovery] = []
        for item in body.notes:
            validate_boundary(path, item.meeting_ended, item.boundary_sequence, item.max_sequence)
            if item.meeting_ended and item.boundary_sequence != item.max_sequence:
                raise LiveContractError(f"{path}: 종료 경계가 maxSequence와 다릅니다")
            discoveries.append(
                MeetingDiscovery(
                    note_id=parse_wire_tsid(item.note_id, path),
                    meeting_ended=item.meeting_ended,
                    max_sequence=item.max_sequence,
                    boundary_sequence=item.boundary_sequence,
                )
            )
        return tuple(discoveries)

    async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPage:
        note_wire = to_wire_tsid(note_id)
        if not 0 <= after_sequence <= INT64_MAX:
            raise LiveContractError("segments: after_sequence가 signed int64 범위 밖입니다")
        path = f"/internal/v1/notes/{note_wire}/transcript"
        response = await self._get(
            path,
            params={"after": after_sequence, "limit": 500},
            failure_type=LiveRetryableError,
        )
        # **discovery 와 이 호출 사이에 노트가 사라질 수 있습니다.** 계약 위반으로 다루면
        # 그 lane 이 매 cycle 같은 오류로 재시도합니다. snapshot 과 같은 신호를 내서
        # 서비스가 `STOPPED_NOT_FOUND` 로 lane 을 멈추게 합니다.
        if response.status_code == 404:
            require_error_code(response, path, "NOTE_NOT_FOUND")
            raise LiveSnapshotStoppedError(f"{path}: note를 찾을 수 없습니다")
        body = read_success(
            response, path, SuccessResponse[SegmentsBody], LiveRetryableError, _READ_ERROR_CODES
        ).data
        validate_boundary(path, body.meeting_ended, body.boundary_sequence)
        sequences = tuple(item.sequence for item in body.segments)
        if sequences and sequences != tuple(range(after_sequence + 1, sequences[-1] + 1)):
            raise LiveContractError(f"{path}: segment sequence가 연속하지 않습니다")
        if body.boundary_sequence is not None and sequences:
            if sequences[-1] > body.boundary_sequence:
                raise LiveContractError(f"{path}: segment가 종료 경계를 넘었습니다")
        return SegmentPage(
            note_id=note_id,
            meeting_ended=body.meeting_ended,
            boundary_sequence=body.boundary_sequence,
            segments=tuple(to_committed_segment(item, path) for item in body.segments),
        )

    async def load_snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> ClassificationSnapshot:
        note_wire = to_wire_tsid(note_id)
        if not 1 <= from_sequence <= to_sequence <= INT64_MAX:
            raise LiveContractError("snapshot: sequence 범위가 올바르지 않습니다")
        path = f"/internal/v1/notes/{note_wire}/transcript-analysis-snapshot"
        params = {"afterSequence": from_sequence - 1, "toSequence": to_sequence}
        context_from_sequence = None
        if from_sequence > 1:
            context_from_sequence = max(1, from_sequence - self._max_context_segments)
            params["contextFromSequence"] = context_from_sequence
        response = await self._get(
            path,
            params=params,
            failure_type=LiveRetryableError,
        )
        if response.status_code == 404:
            require_error_code(response, path, "NOTE_NOT_FOUND")
            raise LiveSnapshotStoppedError(f"{path}: note를 찾을 수 없습니다")
        if response.status_code == 422:
            require_error_code(response, path, "CONTEXT_SNAPSHOT_RANGE_INVALID")
            raise LiveContractError(f"{path}: snapshot 범위를 server가 거부했습니다")
        body = read_success(
            response, path, SuccessResponse[SnapshotBody], LiveRetryableError, _READ_ERROR_CODES
        ).data
        if body.note_id != note_wire:
            raise LiveContractError(f"{path}: 응답 noteId가 요청과 다릅니다")
        validate_boundary(path, body.meeting_ended, body.boundary_sequence, body.max_sequence)
        batch = body.batch
        sequences = tuple(item.sequence for item in batch.segments)
        expected = tuple(range(from_sequence, to_sequence + 1))
        if (batch.from_sequence, batch.to_sequence) != (from_sequence, to_sequence):
            raise LiveContractError(f"{path}: 응답 batch 범위가 요청과 다릅니다")
        if sequences != expected or to_sequence > body.max_sequence:
            raise LiveContractError(f"{path}: 응답 batch sequence가 계약과 다릅니다")
        before_sequences = tuple(item.sequence for item in body.before_sequence)
        expected_before = (
            tuple(range(context_from_sequence, from_sequence))
            if context_from_sequence is not None
            else ()
        )
        if before_sequences != expected_before:
            raise LiveContractError(f"{path}: 응답 beforeSequence 범위가 요청과 다릅니다")
        if body.boundary_sequence is not None and to_sequence > body.boundary_sequence:
            raise LiveContractError(f"{path}: snapshot이 종료 경계를 넘었습니다")
        return to_snapshot(body, path, context_from_sequence=context_from_sequence)

    async def apply_run(self, note_id: Tsid, *, run_key: str, payload: bytes) -> ApplyResult:
        note_wire = to_wire_tsid(note_id)
        run_wire = to_wire_run_id(run_key)
        path = f"/internal/v1/notes/{note_wire}/transcript-analysis-runs/{run_wire}"
        try:
            response = await self._client.put(
                path, content=payload, headers={"Content-Type": "application/json"}
            )
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            raise LiveRetryableError(failure_message(path, error)) from error
        except httpx.TransportError as error:
            raise LiveUnknownApplyResultError(failure_message(path, error)) from error
        except httpx.InvalidURL as error:
            raise LiveContractError(failure_message(path, error)) from error
        except httpx.HTTPError as error:
            raise LiveUnknownApplyResultError(failure_message(path, error)) from error
        terminal = terminal_result(response, path)
        if terminal is not None:
            return terminal
        body = read_success(
            response,
            path,
            SuccessResponse[RunBody],
            LiveUnknownApplyResultError,
            _APPLY_ERROR_CODES,
        ).data
        if body.run_id != run_wire:
            raise LiveContractError(f"{path}: 응답 runId가 요청과 다릅니다")
        if body.status is ApplyStatus.IN_PROGRESS or body.status in _REJECTED_STATUSES:
            raise LiveContractError(f"{path}: HTTP 200 status가 apply 계약과 다릅니다")
        return ApplyResult(status=ApplyStatus(body.status))

    async def recover_run(
        self, note_id: Tsid, *, run_key: str, expected_payload_hash: str
    ) -> ApplyResult | None:
        """같은 runId 의 결과를 되읽습니다. 본문 해시는 계약에서 사라져 대조하지 않습니다."""
        note_wire = to_wire_tsid(note_id)
        run_wire = to_wire_run_id(run_key)
        path = f"/internal/v1/notes/{note_wire}/transcript-analysis-runs/{run_wire}"
        response = await self._get(path, params=None, failure_type=LiveRecoveryTransientError)
        if response.status_code == 404:
            require_error_code(response, path, "CONTEXT_RUN_NOT_FOUND")
            return None
        # 회수의 거절은 422 가 아니라 200 본문으로 옵니다. 422 는 PUT 에만 있는 코드라 여기서는
        # 계약 위반이고, 아래 read_success 가 lane 을 세웁니다.
        body = read_success(
            response,
            path,
            SuccessResponse[RunBody],
            LiveRecoveryTransientError,
            _RECOVER_ERROR_CODES,
        ).data
        if body.run_id != run_wire:
            raise LiveContractError(f"{path}: 응답 runId가 요청과 다릅니다")
        if body.status in _REJECTED_STATUSES:
            if body.rejection_reason is None:
                raise LiveContractError(f"{path}: 거절된 run 에 rejectionReason 이 없습니다")
            return ApplyResult(ApplyStatus(body.status), body.rejection_reason)
        return ApplyResult(status=ApplyStatus(body.status))

    async def _get(
        self,
        path: str,
        *,
        params: dict[str, int] | None,
        failure_type: type[LiveContextError],
    ) -> httpx.Response:
        try:
            return await self._client.get(path, params=params)
        except (httpx.InvalidURL, httpx.UnsupportedProtocol, httpx.LocalProtocolError) as error:
            raise LiveContractError(failure_message(path, error)) from error
        except httpx.RequestError as error:
            raise failure_type(failure_message(path, error)) from error
        except httpx.HTTPError as error:
            raise LiveContractError(failure_message(path, error)) from error
