from collections.abc import Mapping

import httpx

from heymoa.application.dto.live_context import ClassificationSnapshot
from heymoa.application.dto.live_dispatch import (
    ApplyResult,
    MeetingDiscovery,
)
from heymoa.application.dto.live_segments import SegmentPage
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.errors import (
    LiveContextError,
    LiveContractError,
    LiveRecoveryTransientError,
    LiveRetryableError,
    LiveSnapshotRequeryError,
    LiveSnapshotStoppedError,
    LiveUnknownApplyResultError,
)
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.live.source import LiveSource
from heymoa.domain.value_objects.live_dispatch import ApplyStatus
from heymoa.infrastructure.server.live_context_mapping import (
    committed_segment,
    input_tsid,
    parse_payload_hash,
    parse_tsid_body,
    snapshot,
    validate_boundary,
)
from heymoa.infrastructure.server.live_context_responses import (
    failure,
    input_run_key,
    read,
    require_error,
    terminal_error,
)
from heymoa.infrastructure.server.schemas.live_context import (
    INT64_MAX,
    ApplyResponse,
    DiscoveryResponse,
    SegmentsResponse,
    SnapshotResponse,
)

__all__ = ["HttpLiveContext"]

type ErrorCodes = Mapping[int, frozenset[str]]
_READ_ERROR_CODES: ErrorCodes = {
    400: frozenset({"BAD_REQUEST"}),
    401: frozenset({"UNAUTHORIZED"}),
}
_APPLY_ERROR_CODES: ErrorCodes = {
    **_READ_ERROR_CODES,
    404: frozenset({"NOTE_NOT_FOUND", "CONTEXT_RUN_NOT_FOUND"}),
    # 같은 runKey 를 다른 노트나 다른 payload 로 부른 것입니다. lane 을 세우는 것은 같지만,
    # **여기 없으면 진단이 "계약과 다릅니다" 로 나갑니다** — 계약에 있는 코드라서, 보는
    # 사람이 없는 서버 위반을 찾으러 갑니다.
    409: frozenset({"CONTEXT_RUN_KEY_NOTE_MISMATCH", "CONTEXT_RUN_KEY_PAYLOAD_MISMATCH"}),
}


class HttpLiveContext(LiveSource, LiveRuns):
    def __init__(self, client: httpx.AsyncClient, max_context_segments: int) -> None:
        self._client = client
        self._max_context_segments = max_context_segments
        """snapshot 요청에 실을 이전 전사의 개수입니다. 넓게 주면 shortlist 와 렌더 입력이
        실제 배포보다 넓어져서, 같은 값으로 재지 않으면 평가가 거짓이 됩니다."""

    async def discover(self) -> tuple[MeetingDiscovery, ...]:
        path = "/internal/v1/notes/transcript-cursors"
        response = await self._get(path, params=None, failure_type=LiveRetryableError)
        body = read(response, path, DiscoveryResponse, LiveRetryableError, _READ_ERROR_CODES).data
        discoveries: list[MeetingDiscovery] = []
        for item in body.notes:
            validate_boundary(path, item.meeting_ended, item.boundary_sequence, item.max_sequence)
            if item.meeting_ended and item.boundary_sequence != item.max_sequence:
                raise LiveContractError(f"{path}: 종료 경계가 maxSequence와 다릅니다")
            discoveries.append(
                MeetingDiscovery(
                    note_id=parse_tsid_body(item.note_id, path),
                    meeting_ended=item.meeting_ended,
                    max_sequence=item.max_sequence,
                    boundary_sequence=item.boundary_sequence,
                )
            )
        return tuple(discoveries)

    async def segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPage:
        note_wire = input_tsid(note_id)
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
            require_error(response, path, "NOTE_NOT_FOUND")
            raise LiveSnapshotStoppedError(f"{path}: note를 찾을 수 없습니다")
        body = read(response, path, SegmentsResponse, LiveRetryableError, _READ_ERROR_CODES).data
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
            segments=tuple(committed_segment(item, path) for item in body.segments),
        )

    async def snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> ClassificationSnapshot:
        note_wire = input_tsid(note_id)
        if not 1 <= from_sequence <= to_sequence <= INT64_MAX:
            raise LiveContractError("snapshot: sequence 범위가 올바르지 않습니다")
        path = f"/internal/v1/notes/{note_wire}/classification-snapshot"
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
            require_error(response, path, "NOTE_NOT_FOUND")
            raise LiveSnapshotStoppedError(f"{path}: note를 찾을 수 없습니다")
        if response.status_code == 409:
            require_error(response, path, "CONTEXT_SNAPSHOT_STALE")
            raise LiveSnapshotRequeryError(f"{path}: snapshot 범위를 다시 조회해야 합니다")
        if response.status_code == 422:
            require_error(response, path, "CONTEXT_SNAPSHOT_RANGE_INVALID")
            raise LiveContractError(f"{path}: snapshot 범위를 server가 거부했습니다")
        body = read(response, path, SnapshotResponse, LiveRetryableError, _READ_ERROR_CODES).data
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
        return snapshot(body, path, context_from_sequence=context_from_sequence)

    async def apply(self, note_id: Tsid, *, run_key: str, payload: bytes) -> ApplyResult:
        note_wire = input_tsid(note_id)
        run_wire = input_run_key(run_key)
        payload_hash = parse_payload_hash(payload)
        path = f"/internal/v1/notes/{note_wire}/classification-runs/{run_wire}"
        try:
            response = await self._client.put(
                path, content=payload, headers={"Content-Type": "application/json"}
            )
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            raise LiveRetryableError(failure(path, error)) from error
        except httpx.TransportError as error:
            raise LiveUnknownApplyResultError(failure(path, error)) from error
        except httpx.InvalidURL as error:
            raise LiveContractError(failure(path, error)) from error
        except httpx.HTTPError as error:
            raise LiveUnknownApplyResultError(failure(path, error)) from error
        terminal = terminal_error(response, path)
        if terminal is not None:
            return terminal
        body = read(
            response,
            path,
            ApplyResponse,
            LiveUnknownApplyResultError,
            _APPLY_ERROR_CODES,
        ).data
        if body.run_key != run_wire:
            raise LiveContractError(f"{path}: 응답 runKey가 요청과 다릅니다")
        if body.status in {
            ApplyStatus.IN_PROGRESS,
            ApplyStatus.REJECTED_STALE,
            ApplyStatus.REJECTED_INVALID,
        }:
            raise LiveContractError(f"{path}: HTTP 200 status가 apply 계약과 다릅니다")
        if body.payload_hash != payload_hash:
            raise LiveContractError(f"{path}: 응답 payloadHash가 요청과 다릅니다")
        return ApplyResult(status=ApplyStatus(body.status))

    async def recover(
        self, note_id: Tsid, *, run_key: str, expected_payload_hash: str
    ) -> ApplyResult | None:
        note_wire = input_tsid(note_id)
        run_wire = input_run_key(run_key)
        path = f"/internal/v1/notes/{note_wire}/classification-runs/{run_wire}"
        response = await self._get(path, params=None, failure_type=LiveRecoveryTransientError)
        if response.status_code == 404:
            require_error(response, path, "CONTEXT_RUN_NOT_FOUND")
            return None
        terminal = terminal_error(response, path)
        if terminal is not None:
            return terminal
        body = read(
            response, path, ApplyResponse, LiveRecoveryTransientError, _READ_ERROR_CODES
        ).data
        if body.run_key != run_wire:
            raise LiveContractError(f"{path}: 응답 runKey가 요청과 다릅니다")
        if body.payload_hash != expected_payload_hash:
            raise LiveContractError(f"{path}: 응답 payloadHash가 durable 값과 다릅니다")
        if body.status in {ApplyStatus.REJECTED_STALE, ApplyStatus.REJECTED_INVALID}:
            raise LiveContractError(f"{path}: HTTP 200 status가 recovery 계약과 다릅니다")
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
            raise LiveContractError(failure(path, error)) from error
        except httpx.RequestError as error:
            raise failure_type(failure(path, error)) from error
        except httpx.HTTPError as error:
            raise LiveContractError(failure(path, error)) from error
