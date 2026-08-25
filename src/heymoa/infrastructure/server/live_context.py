from collections.abc import Mapping

import httpx
from pydantic import BaseModel, ValidationError

from heymoa.application.dto.live_context import ClassificationSnapshot
from heymoa.application.dto.live_dispatch import (
    ApplyResult,
    MeetingDiscovery,
    SegmentPage,
)
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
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
from heymoa.infrastructure.server.schemas.live_context import (
    INT64_MAX,
    AppErrorResponse,
    ApplyResponse,
    DiscoveryResponse,
    SegmentsResponse,
    SnapshotResponse,
)

__all__ = ["HttpLiveContext"]

type ErrorCodes = Mapping[int, frozenset[str]]
MAX_CONTEXT_SEGMENTS = 40
"""snapshot 요청에 실을 이전 전사의 개수입니다.

**공개합니다.** 검증 harness가 같은 값을 써야 실제 배포 조건으로 재집니다 — 더 넓게 주면
shortlist와 렌더 입력이 실제보다 넓어져 평가가 거짓이 됩니다.
"""
_READ_ERROR_CODES: ErrorCodes = {
    400: frozenset({"BAD_REQUEST"}),
    401: frozenset({"UNAUTHORIZED"}),
}
_APPLY_ERROR_CODES: ErrorCodes = {
    **_READ_ERROR_CODES,
    404: frozenset({"NOTE_NOT_FOUND", "CONTEXT_RUN_NOT_FOUND"}),
}
_TERMINAL_ERROR_STATUSES = {
    (409, "CONTEXT_SNAPSHOT_STALE"): ApplyStatus.REJECTED_STALE,
    (422, "CONTEXT_APPLY_INVALID"): ApplyStatus.REJECTED_INVALID,
}


class HttpLiveContext(LiveSource, LiveRuns):
    def __init__(self, client: httpx.AsyncClient) -> None:
        self._client = client

    async def discover(self) -> tuple[MeetingDiscovery, ...]:
        path = "/internal/v1/transcript-updates"
        response = await self._get(path, params=None, failure_type=LiveRetryableError)
        body = _read(response, path, DiscoveryResponse, LiveRetryableError, _READ_ERROR_CODES).data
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
        path = f"/internal/v1/notes/{note_wire}/transcript-segments"
        response = await self._get(
            path,
            params={"after": after_sequence, "limit": 500},
            failure_type=LiveRetryableError,
        )
        body = _read(response, path, SegmentsResponse, LiveRetryableError, _READ_ERROR_CODES).data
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
        path = f"/internal/v1/notes/{note_wire}/context-classification/snapshot"
        params = {"afterSequence": from_sequence - 1, "toSequence": to_sequence}
        context_from_sequence = None
        if from_sequence > 1:
            context_from_sequence = max(1, from_sequence - MAX_CONTEXT_SEGMENTS)
            params["contextFromSequence"] = context_from_sequence
        response = await self._get(
            path,
            params=params,
            failure_type=LiveRetryableError,
        )
        if response.status_code == 404:
            _require_error(response, path, "NOTE_NOT_FOUND")
            raise LiveSnapshotStoppedError(f"{path}: note를 찾을 수 없습니다")
        if response.status_code == 409:
            _require_error(response, path, "CONTEXT_SNAPSHOT_STALE")
            raise LiveSnapshotRequeryError(f"{path}: snapshot 범위를 다시 조회해야 합니다")
        if response.status_code == 422:
            _require_error(response, path, "CONTEXT_SNAPSHOT_RANGE_INVALID")
            raise LiveContractError(f"{path}: snapshot 범위를 server가 거부했습니다")
        body = _read(response, path, SnapshotResponse, LiveRetryableError, _READ_ERROR_CODES).data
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
        run_wire = _input_run_key(run_key)
        payload_hash = parse_payload_hash(payload)
        path = f"/internal/v1/notes/{note_wire}/context-classification/runs/{run_wire}"
        try:
            response = await self._client.put(
                path, content=payload, headers={"Content-Type": "application/json"}
            )
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            raise LiveRetryableError(_failure(path, error)) from error
        except httpx.TransportError as error:
            raise LiveUnknownApplyResultError(_failure(path, error)) from error
        except httpx.InvalidURL as error:
            raise LiveContractError(_failure(path, error)) from error
        except httpx.HTTPError as error:
            raise LiveUnknownApplyResultError(_failure(path, error)) from error
        terminal_error = _terminal_error(response, path)
        if terminal_error is not None:
            return terminal_error
        body = _read(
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
        run_wire = _input_run_key(run_key)
        path = f"/internal/v1/notes/{note_wire}/context-classification/runs/{run_wire}"
        response = await self._get(path, params=None, failure_type=LiveRecoveryTransientError)
        if response.status_code == 404:
            _require_error(response, path, "CONTEXT_RUN_NOT_FOUND")
            return None
        terminal_error = _terminal_error(response, path)
        if terminal_error is not None:
            return terminal_error
        body = _read(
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
            raise LiveContractError(_failure(path, error)) from error
        except httpx.RequestError as error:
            raise failure_type(_failure(path, error)) from error
        except httpx.HTTPError as error:
            raise LiveContractError(_failure(path, error)) from error


def _read[B: BaseModel](
    response: httpx.Response,
    path: str,
    body_type: type[B],
    server_failure_type: type[LiveContextError],
    error_codes: ErrorCodes,
) -> B:
    if response.status_code >= 500:
        raise server_failure_type(f"{path}: server가 일시적으로 실패했습니다")
    if response.status_code != 200:
        code = _parse(response, path, AppErrorResponse).error.code
        if code not in error_codes.get(response.status_code, frozenset()):
            raise LiveContractError(f"{path}: HTTP status와 error.code가 계약과 다릅니다")
        if response.status_code == 401:
            raise LiveAuthError(f"{path}: 인증에 실패했습니다")
        raise LiveContractError(f"{path}: server가 요청 계약을 거부했습니다")
    return _parse(response, path, body_type)


def _require_error(response: httpx.Response, path: str, expected_code: str) -> None:
    code = _parse(response, path, AppErrorResponse).error.code
    if code != expected_code:
        raise LiveContractError(f"{path}: HTTP status와 error.code가 계약과 다릅니다")


def _terminal_error(response: httpx.Response, path: str) -> ApplyResult | None:
    if response.status_code not in {409, 422}:
        return None
    code = _parse(response, path, AppErrorResponse).error.code
    status = _TERMINAL_ERROR_STATUSES.get((response.status_code, code))
    return ApplyResult(status, code) if status is not None else None


def _parse[B: BaseModel](response: httpx.Response, path: str, body_type: type[B]) -> B:
    try:
        return body_type.model_validate_json(response.content, strict=True)
    except (ValidationError, ValueError) as error:
        raise LiveContractError(_failure(path, error)) from error


def _failure(path: str, error: BaseException) -> str:
    return f"{path}: {type(error).__name__}"


def _input_run_key(run_key: str) -> str:
    if not isinstance(run_key, str) or not 1 <= len(run_key) <= 64:
        raise LiveContractError("runKey가 opaque wire 계약과 다릅니다")
    if any(
        not (character.isascii() and (character.isalnum() or character in "_-"))
        for character in run_key
    ):
        raise LiveContractError("runKey가 opaque wire 계약과 다릅니다")
    return run_key
