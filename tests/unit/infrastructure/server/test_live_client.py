from copy import deepcopy
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.live.errors import (
    LiveAuthError,
    LiveContractError,
    LiveRecoveryTransientError,
    LiveRetryableError,
    LiveSnapshotStoppedError,
    LiveUnknownApplyResultError,
)
from heymoa.domain.value_objects.live_dispatch import ApplyStatus
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from tests.unit.infrastructure.server.live_client_fixtures import (
    DISCOVERY,
    ERROR,
    NOTE_ID,
    PAYLOAD,
    RUN_KEY,
    SEGMENTS,
    SNAPSHOT,
    TOKEN,
    Call,
    Handler,
    apply_response,
    error_response,
)
from tests.unit.infrastructure.server.live_client_fixtures import (
    apply_call as _apply,
)
from tests.unit.infrastructure.server.live_client_fixtures import (
    context as _context,
)
from tests.unit.infrastructure.server.live_client_fixtures import (
    discover_call as _discover,
)
from tests.unit.infrastructure.server.live_client_fixtures import (
    invalid_url as _invalid_url,
)
from tests.unit.infrastructure.server.live_client_fixtures import (
    recover_call as _recover,
)
from tests.unit.infrastructure.server.live_client_fixtures import (
    reply as _reply,
)
from tests.unit.infrastructure.server.live_client_fixtures import (
    segments_call as _segments,
)
from tests.unit.infrastructure.server.live_client_fixtures import (
    snapshot_call as _snapshot,
)
from tests.unit.infrastructure.server.live_client_fixtures import (
    transport_error as _transport_error,
)


async def test_discovery_요청과_종료_경계를_그대로_옮깁니다() -> None:
    context, seen = _context(_reply(DISCOVERY))

    result = await context.discover_meetings()

    assert (seen[0].method, seen[0].url.path, seen[0].url.query) == (
        "GET",
        "/internal/v1/notes/transcript-cursors",
        b"",
    )
    assert seen[0].headers[INTERNAL_TOKEN_HEADER] == TOKEN
    assert (result[0].note_id.to_string(), result[0].boundary_sequence) == (NOTE_ID, 2)


async def test_discovery_는_따라가는_회의를_noteId_반복으로_보냅니다() -> None:
    """**안 따라가면 요청이 예전과 한 글자도 다르지 않습니다.** 옛 server 는 모르는 쿼리를
    버리므로 새 ai 가 옛 server 를 만나도 목록은 그대로 옵니다."""
    other = RUN_KEY
    context, seen = _context(_reply(DISCOVERY))

    await context.discover_meetings(following=(parse_tsid(NOTE_ID), parse_tsid(other)))

    assert seen[0].url.query == f"noteId={NOTE_ID}&noteId={other}".encode()


async def test_segments는_after와_최대_limit을_보내고_maxSequence를_추정하지_않습니다() -> None:
    context, seen = _context(_reply(SEGMENTS))

    page = await context.load_segments(parse_tsid(NOTE_ID), after_sequence=1)

    assert (seen[0].method, seen[0].url.path, seen[0].url.query) == (
        "GET",
        f"/internal/v1/notes/{NOTE_ID}/transcript",
        b"after=1&limit=500",
    )
    assert not hasattr(page, "max_sequence")
    assert page.note_id.to_string() == NOTE_ID
    assert page.segments[0].finalized_at == datetime(2026, 8, 22, 1, 2, 3, 4000, tzinfo=UTC)


async def test_segments의_note_없음은_계약_위반이_아니라_lane_정지다() -> None:
    """**discovery 와 이 호출 사이에 노트가 사라질 수 있습니다.**

    계약 위반으로 다루면 그 lane 이 매 cycle 같은 오류로 재시도합니다. 실제 server 가
    이 자리에서 `404 NOTE_NOT_FOUND` 를 냅니다.
    """
    body = {
        "success": False,
        "data": None,
        "error": {"code": "NOTE_NOT_FOUND", "message": "노트를 찾을 수 없습니다.", "details": None},
    }
    context, _ = _context(_reply(body, status=404))

    with pytest.raises(LiveSnapshotStoppedError):
        await context.load_segments(parse_tsid(NOTE_ID), after_sequence=0)


@pytest.mark.parametrize("finalized_at", ["2026-08-22T01:02:03Z", "2026-08-22T01:02:03.123456Z"])
async def test_segments의_finalizedAt은_일반_ISO_date_time을_받습니다(finalized_at: str) -> None:
    body = deepcopy(SEGMENTS)
    body["data"]["segments"][0]["finalizedAt"] = finalized_at
    context, _ = _context(_reply(body))

    page = await context.load_segments(parse_tsid(NOTE_ID), after_sequence=1)

    assert page.segments[0].finalized_at.tzinfo is not None


async def test_snapshot은_범위와_server가_만든_전체_snapshot을_옮깁니다() -> None:
    context, seen = _context(_reply(SNAPSHOT))

    snapshot = await context.load_snapshot(parse_tsid(NOTE_ID), from_sequence=2, to_sequence=2)

    assert (seen[0].url.path, seen[0].url.query) == (
        f"/internal/v1/notes/{NOTE_ID}/transcript-analysis-snapshot",
        b"afterSequence=1&toSequence=2&contextFromSequence=1",
    )
    assert snapshot.batch[0].text == "배포 순서를 정했습니다."
    assert snapshot.proposals[0].kind is ProposalKind.DECISION
    assert snapshot.boundary_sequence == 2


async def test_snapshot의_명제_번호는_목록_순서입니다() -> None:
    """계약에서 ordinal 이 빠졌습니다. 모델에게 보여줄 번호는 우리가 매깁니다."""
    body = deepcopy(SNAPSHOT)
    second = {**body["data"]["proposals"][0], "proposalId": "0HZX2K7M9Q4AH"}
    body["data"]["proposals"].append(second)
    context, _ = _context(_reply(body))

    snapshot = await context.load_snapshot(parse_tsid(NOTE_ID), from_sequence=2, to_sequence=2)

    assert [item.id for item in snapshot.proposals][1:] == [parse_tsid("0HZX2K7M9Q4AH")]


@pytest.mark.parametrize("field", ["schemaVersion", "snapshotKey"])
async def test_snapshot의_옛_필드가_오면_계약_차단입니다(field: str) -> None:
    body = deepcopy(SNAPSHOT)
    body["data"][field] = 1
    context, _ = _context(_reply(body))

    with pytest.raises(LiveContractError):
        await _snapshot(context)


async def test_배치_발화의_시작_시각을_싣습니다() -> None:
    """**검색 결과의 시각이 여기서 옵니다.** 버리면 그 배치가 [00:00] 으로 보입니다."""
    context, _ = _context(_reply(SNAPSHOT))

    snapshot = await context.load_snapshot(parse_tsid(NOTE_ID), from_sequence=2, to_sequence=2)

    assert snapshot.batch[0].started_at_ms == 1500


@pytest.mark.parametrize(
    ("from_sequence", "to_sequence", "expected_query"),
    [
        (1, 1, b"afterSequence=0&toSequence=1"),
        (41, 41, b"afterSequence=40&toSequence=41&contextFromSequence=1"),
        (42, 42, b"afterSequence=41&toSequence=42&contextFromSequence=2"),
    ],
)
async def test_snapshot은_batch_직전_최대_40개_context_범위를_요청합니다(
    from_sequence: int,
    to_sequence: int,
    expected_query: bytes,
) -> None:
    body = deepcopy(SNAPSHOT)
    body["data"]["batch"] = {
        "fromSequence": from_sequence,
        "toSequence": to_sequence,
        "segments": [
            {
                "segmentId": "0HZX2K7M9Q4AH",
                "sequence": from_sequence,
                "text": "현재 발화",
                "startedAtMs": 0,
                "endedAtMs": 1000,
            }
        ],
    }
    context_from = max(1, from_sequence - 40) if from_sequence > 1 else None
    body["data"]["beforeSequence"] = [
        {
            "segmentId": "0HZX2K7M9Q4AH",
            "sequence": sequence,
            "text": "이전 발화",
            "startedAtMs": 0,
            "endedAtMs": 1000,
        }
        for sequence in range(context_from or from_sequence, from_sequence)
    ]
    body["data"]["maxSequence"] = to_sequence
    body["data"]["boundarySequence"] = None
    body["data"]["meetingEnded"] = False
    context, seen = _context(_reply(body))

    await context.load_snapshot(
        parse_tsid(NOTE_ID),
        from_sequence=from_sequence,
        to_sequence=to_sequence,
    )

    assert seen[0].url.query == expected_query


async def test_snapshot의_beforeSequence가_요청한_context_연속범위가_아니면_차단합니다() -> None:
    body = deepcopy(SNAPSHOT)
    body["data"]["beforeSequence"] = []
    context, _ = _context(_reply(body))

    with pytest.raises(LiveContractError):
        await context.load_snapshot(parse_tsid(NOTE_ID), from_sequence=2, to_sequence=2)


async def test_snapshot의_불변식_위반은_계약_차단으로_옮깁니다() -> None:
    body = deepcopy(SNAPSHOT)
    body["data"]["proposals"].append(deepcopy(body["data"]["proposals"][0]))
    context, _ = _context(_reply(body))

    with pytest.raises(LiveContractError) as caught:
        await context.load_snapshot(parse_tsid(NOTE_ID), from_sequence=2, to_sequence=2)

    assert type(caught.value.__cause__).__name__ == "SnapshotValidationError"


async def test_apply는_canonical_bytes를_재직렬화하지_않고_content로_보냅니다() -> None:
    context, seen = _context(_reply(apply_response()))

    result = await context.apply_run(parse_tsid(NOTE_ID), run_key=RUN_KEY, payload=PAYLOAD)

    assert (seen[0].method, seen[0].url.path) == (
        "PUT",
        f"/internal/v1/notes/{NOTE_ID}/transcript-analysis-runs/{RUN_KEY}",
    )
    assert seen[0].headers["Content-Type"] == "application/json"
    assert seen[0].content == PAYLOAD
    assert result.status is ApplyStatus.APPLIED


@pytest.mark.parametrize(
    "status",
    ["APPLIED", "PARTIAL_RECORDED", "REJECTED_OUTPUT"],
)
async def test_apply의_terminal_status를_손실_없이_보존합니다(status: str) -> None:
    context, _ = _context(_reply(apply_response(status)))

    result = await context.apply_run(parse_tsid(NOTE_ID), run_key=RUN_KEY, payload=PAYLOAD)

    assert result.status.value == status


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (400, "BAD_REQUEST"),
        (409, "CONTEXT_RUN_KEY_NOTE_MISMATCH"),
    ],
)
async def test_apply_4xx는_정확한_code여도_계약_차단입니다(status: int, code: str) -> None:
    context, _ = _context(_reply(error_response(code), status))

    with pytest.raises(LiveContractError):
        await context.apply_run(parse_tsid(NOTE_ID), run_key=RUN_KEY, payload=PAYLOAD)


async def test_apply_404는_lane_정지_신호입니다() -> None:
    """snapshot 과 적용 사이에 노트가 지워진 자리입니다. 계약 위반으로 세우면 「사람이 고쳐야」
    오류가 나고 지운 노트의 행을 치우지 않습니다."""
    context, _ = _context(_reply(error_response("NOTE_NOT_FOUND"), 404))

    with pytest.raises(LiveSnapshotStoppedError):
        await context.apply_run(parse_tsid(NOTE_ID), run_key=RUN_KEY, payload=PAYLOAD)


async def test_계약에_있는_409는_요청_거부로_진단합니다() -> None:
    """차단하는 것은 같고 **무엇을 고쳐야 하는지**가 다릅니다.

    계약에 있는 코드를 "계약과 다릅니다"로 내면 보는 사람이 없는 서버 위반을 찾으러 갑니다.
    """
    context, _ = _context(_reply(error_response("CONTEXT_RUN_KEY_NOTE_MISMATCH"), 409))

    with pytest.raises(LiveContractError, match="요청 계약을 거부"):
        await context.apply_run(parse_tsid(NOTE_ID), run_key=RUN_KEY, payload=PAYLOAD)


async def test_REJECTED_INVALID는_계약_차단입니다() -> None:
    context, _ = _context(_reply(apply_response("REJECTED_INVALID")))

    with pytest.raises(LiveContractError):
        await context.apply_run(parse_tsid(NOTE_ID), run_key=RUN_KEY, payload=PAYLOAD)


@pytest.mark.parametrize("code", ["CONTEXT_APPLY_REJECTED", "BAD_REQUEST"])
async def test_계약_밖_code의_422는_거절이_아니라_계약_차단입니다(code: str) -> None:
    """**거절로 받는 것은 합의된 짝 하나뿐입니다.** status 만 보고 받으면 우리가 모르는
    422 가 시도 종료로 조용히 흘러가고, 그때 lane 은 잘못된 payload 를 계속 만듭니다.
    """
    context, _ = _context(_reply(error_response(code), 422))

    with pytest.raises(LiveContractError):
        await context.apply_run(parse_tsid(NOTE_ID), run_key=RUN_KEY, payload=PAYLOAD)


async def test_apply의_422는_REJECTED_INVALID로_복원합니다() -> None:
    """거절 사유는 서버 run 행에만 남고 응답에는 code 하나뿐입니다."""
    context, _ = _context(_reply(error_response("CONTEXT_APPLY_INVALID"), 422))

    result = await context.apply_run(parse_tsid(NOTE_ID), run_key=RUN_KEY, payload=PAYLOAD)

    assert (result.status, result.failure) == (
        ApplyStatus.REJECTED_INVALID,
        "CONTEXT_APPLY_INVALID",
    )


async def test_409_STALE은_계약에서_사라져_계약_차단입니다() -> None:
    """snapshotKey 가 없어져 낡음 거절이 없습니다. 오면 서버가 옛 계약입니다."""
    context, _ = _context(_reply(error_response("CONTEXT_SNAPSHOT_STALE"), 409))

    with pytest.raises(LiveContractError):
        await context.apply_run(parse_tsid(NOTE_ID), run_key=RUN_KEY, payload=PAYLOAD)


@pytest.mark.parametrize("call", [_discover, _segments, _snapshot, _apply, _recover])
async def test_401_UNAUTHORIZED는_모든_surface에서_인증_차단입니다(call: Call) -> None:
    context, _ = _context(_reply(error_response("UNAUTHORIZED"), 401))

    with pytest.raises(LiveAuthError):
        await call(context)


async def test_snapshot_404는_lane_정지_신호입니다() -> None:
    context, _ = _context(_reply(error_response("NOTE_NOT_FOUND"), 404))

    with pytest.raises(LiveSnapshotStoppedError):
        await _snapshot(context)


async def test_recovery_404는_같은_bytes_PUT을_허용하는_not_found입니다() -> None:
    context, seen = _context(_reply(error_response("CONTEXT_RUN_NOT_FOUND"), 404))

    result = await context.recover_run(
        parse_tsid(NOTE_ID),
        run_key=RUN_KEY,
    )

    assert result is None
    assert seen[0].method == "GET"


@pytest.mark.parametrize(
    ("call", "status", "code"),
    [
        (_snapshot, 404, "NOT_FOUND"),
        (_snapshot, 404, "CONTEXT_SNAPSHOT_STALE"),
        (_snapshot, 409, "NOTE_NOT_FOUND"),
        (_recover, 404, "NOT_FOUND"),
        (_recover, 404, "NOTE_NOT_FOUND"),
    ],
)
async def test_제어_status와_error_code가_정확히_맞아야_합니다(
    call: Call, status: int, code: str
) -> None:
    context, _ = _context(_reply(error_response(code), status))

    with pytest.raises(LiveContractError):
        await call(context)


async def test_snapshot_range_invalid는_합의된_422_code만_계약_차단으로_받습니다() -> None:
    context, _ = _context(_reply(error_response("CONTEXT_SNAPSHOT_RANGE_INVALID"), 422))

    with pytest.raises(LiveContractError):
        await _snapshot(context)


@pytest.mark.parametrize("call", [_discover, _segments, _snapshot, _apply, _recover])
async def test_401의_unknown_code는_인증_신호가_아닌_계약_차단입니다(call: Call) -> None:
    context, _ = _context(_reply(error_response("UNKNOWN"), 401))

    with pytest.raises(LiveContractError):
        await call(context)


@pytest.mark.parametrize(("call", "status"), [(_snapshot, 404), (_recover, 404)])
async def test_제어_status의_malformed_envelope는_계약_차단입니다(call: Call, status: int) -> None:
    context, _ = _context(lambda _: httpx.Response(status, text="<html>not found</html>"))

    with pytest.raises(LiveContractError):
        await call(context)


@pytest.mark.parametrize(
    ("body", "status"),
    [
        (error_response("NOT_FOUND"), 404),
        ({"success": False, "data": None, "error": {"code": "NOTE_NOT_FOUND"}}, 404),
    ],
)
async def test_apply의_unknown_code와_malformed_envelope는_계약_차단입니다(
    body: dict[str, Any], status: int
) -> None:
    context, _ = _context(_reply(body, status))

    with pytest.raises(LiveContractError):
        await _apply(context)


async def test_recovery는_terminal_결과와_정확한_path를_보존합니다() -> None:
    context, seen = _context(_reply(apply_response("PARTIAL_RECORDED")))

    result = await context.recover_run(
        parse_tsid(NOTE_ID),
        run_key=RUN_KEY,
    )

    assert result is not None
    assert result.status is ApplyStatus.PARTIAL_RECORDED
    assert (seen[0].method, seen[0].url.path, seen[0].url.query) == (
        "GET",
        f"/internal/v1/notes/{NOTE_ID}/transcript-analysis-runs/{RUN_KEY}",
        b"",
    )


async def test_recovery_IN_PROGRESS는_진행중_status를_보존합니다() -> None:
    context, _ = _context(_reply(apply_response("IN_PROGRESS")))

    result = await context.recover_run(
        parse_tsid(NOTE_ID),
        run_key=RUN_KEY,
    )

    assert result is not None
    assert result.status is ApplyStatus.IN_PROGRESS


async def test_recovery는_200으로_온_거절을_사유와_함께_복원합니다() -> None:
    """APP-549 부터 회수의 거절은 422 가 아니라 200 + `rejectionReason` 입니다."""
    context, _ = _context(
        _reply(apply_response("REJECTED_INVALID", rejection_reason="TARGET_UNKNOWN"))
    )

    result = await context.recover_run(
        parse_tsid(NOTE_ID),
        run_key=RUN_KEY,
    )

    assert result is not None
    assert (result.status, result.failure) == (ApplyStatus.REJECTED_INVALID, "TARGET_UNKNOWN")


async def test_recovery의_200_거절에_사유가_없으면_계약_차단입니다() -> None:
    context, _ = _context(_reply(apply_response("REJECTED_INVALID")))

    with pytest.raises(LiveContractError, match="rejectionReason"):
        await context.recover_run(parse_tsid(NOTE_ID), run_key=RUN_KEY)


async def test_recovery의_409는_계약_밖이_아니라_요청_거부입니다() -> None:
    """PUT 과 같은 코드인데 GET 만 "계약과 다릅니다" 로 진단하던 비대칭입니다."""
    context, _ = _context(_reply(error_response("CONTEXT_RUN_KEY_NOTE_MISMATCH"), 409))

    with pytest.raises(LiveContractError, match="요청 계약을 거부"):
        await context.recover_run(parse_tsid(NOTE_ID), run_key=RUN_KEY)


async def test_recovery의_422는_거절이_아니라_계약_차단입니다() -> None:
    """422 는 PUT 에만 있는 코드입니다. 회수의 거절은 200 본문으로 옵니다."""
    context, _ = _context(_reply(error_response("CONTEXT_APPLY_INVALID"), 422))

    with pytest.raises(LiveContractError):
        await context.recover_run(parse_tsid(NOTE_ID), run_key=RUN_KEY)


async def test_run_응답에_rejectionReason_이_없으면_계약_차단입니다() -> None:
    """계약상 null 일 수는 있어도 빠질 수는 없는 필드입니다."""
    body = apply_response("APPLIED")
    del body["data"]["rejectionReason"]
    context, _ = _context(_reply(body))

    with pytest.raises(LiveContractError):
        await context.apply_run(parse_tsid(NOTE_ID), run_key=RUN_KEY, payload=PAYLOAD)


@pytest.mark.parametrize(
    ("call", "handler"),
    [
        (_discover, _reply(ERROR, 500)),
        (_segments, _transport_error(httpx.ConnectError)),
        (_snapshot, _transport_error(httpx.ReadTimeout)),
        (_snapshot, _transport_error(httpx.ReadError)),
    ],
)
async def test_read_only_일시_실패는_retryable입니다(call: Call, handler: Handler) -> None:
    context, _ = _context(handler)

    with pytest.raises(LiveRetryableError):
        await call(context)


@pytest.mark.parametrize("call", [_discover, _segments, _snapshot])
@pytest.mark.parametrize("error_type", [httpx.PoolTimeout, httpx.RemoteProtocolError])
async def test_read_only의_retry_safe_RequestError는_retryable입니다(
    call: Call, error_type: type[httpx.TransportError]
) -> None:
    context, _ = _context(_transport_error(error_type))

    with pytest.raises(LiveRetryableError):
        await call(context)


@pytest.mark.parametrize("call", [_discover, _segments, _snapshot, _recover])
@pytest.mark.parametrize("handler", [_invalid_url, _transport_error(httpx.UnsupportedProtocol)])
async def test_GET의_client_config_error는_계약_차단입니다(call: Call, handler: Handler) -> None:
    context, _ = _context(handler)

    with pytest.raises(LiveContractError):
        await call(context)


async def test_apply_connect_실패만_retryable입니다() -> None:
    context, _ = _context(_transport_error(httpx.ConnectError))

    with pytest.raises(LiveRetryableError):
        await context.apply_run(parse_tsid(NOTE_ID), run_key=RUN_KEY, payload=PAYLOAD)


@pytest.mark.parametrize(
    "handler",
    [
        _reply(ERROR, 500),
        _transport_error(httpx.ReadTimeout),
        _transport_error(httpx.ReadError),
        _transport_error(httpx.WriteError),
    ],
)
async def test_apply의_모호한_실패는_UNKNOWN입니다(handler: Handler) -> None:
    context, _ = _context(handler)

    with pytest.raises(LiveUnknownApplyResultError):
        await context.apply_run(parse_tsid(NOTE_ID), run_key=RUN_KEY, payload=PAYLOAD)


@pytest.mark.parametrize(
    "handler",
    [
        _reply(ERROR, 503),
        _transport_error(httpx.ReadError),
        _transport_error(httpx.PoolTimeout),
        _transport_error(httpx.RemoteProtocolError),
    ],
)
async def test_recovery_일시_실패는_기존_상태를_유지하는_신호입니다(handler: Handler) -> None:
    context, _ = _context(handler)

    with pytest.raises(LiveRecoveryTransientError):
        await context.recover_run(
            parse_tsid(NOTE_ID),
            run_key=RUN_KEY,
        )


async def test_snapshot_회의_종료와_boundary가_어긋나면_계약_차단입니다() -> None:
    body = deepcopy(SNAPSHOT)
    body["data"]["meetingEnded"] = False
    context, _ = _context(_reply(body))

    with pytest.raises(LiveContractError):
        await _snapshot(context)


@pytest.mark.parametrize(
    "body",
    [
        {"success": True, "data": DISCOVERY["data"]},
        {**DISCOVERY, "success": "true"},
        {
            **DISCOVERY,
            "data": {"notes": [{**DISCOVERY["data"]["notes"][0], "noteId": "0k9gvjt2c4q2a"}]},
        },
    ],
)
async def test_봉투_schema와_canonical_TSID_불일치는_계약_차단입니다(body: dict[str, Any]) -> None:
    context, _ = _context(_reply(body))

    with pytest.raises(LiveContractError):
        await context.discover_meetings()


async def test_wire_JSON은_snake_case_field를_받지_않습니다() -> None:
    body = deepcopy(DISCOVERY)
    item = body["data"]["notes"][0]
    item["note_id"] = item.pop("noteId")
    context, _ = _context(_reply(body))

    with pytest.raises(LiveContractError):
        await context.discover_meetings()


@pytest.mark.parametrize(
    ("surface", "lower", "upper"),
    [("segments", 2**63, None), ("snapshot", 2**63, 2**63)],
)
async def test_query의_Long도_signed_int64_상한을_넘지_않습니다(
    surface: str, lower: int, upper: int | None
) -> None:
    context, seen = _context(_reply(SEGMENTS if surface == "segments" else SNAPSHOT))

    with pytest.raises(LiveContractError):
        if surface == "segments":
            await context.load_segments(parse_tsid(NOTE_ID), after_sequence=lower)
        else:
            assert upper is not None
            await context.load_snapshot(parse_tsid(NOTE_ID), from_sequence=lower, to_sequence=upper)

    assert seen == []


@pytest.mark.parametrize("field", ["maxSequence", "boundarySequence"])
async def test_discovery의_Long은_signed_int64_상한을_넘지_않습니다(field: str) -> None:
    body = deepcopy(DISCOVERY)
    body["data"]["notes"][0][field] = 2**63
    context, _ = _context(_reply(body))

    with pytest.raises(LiveContractError):
        await context.discover_meetings()


@pytest.mark.parametrize("field", ["sequence", "startedAtMs", "endedAtMs"])
async def test_segments의_Long은_signed_int64_상한을_넘지_않습니다(field: str) -> None:
    body = deepcopy(SEGMENTS)
    body["data"]["segments"][0][field] = 2**63
    context, _ = _context(_reply(body))

    with pytest.raises(LiveContractError):
        await _segments(context)


@pytest.mark.parametrize("field", ["revision", "createdSequence", "lastEvidenceSequence"])
async def test_snapshot_proposal의_Long은_signed_int64_상한을_넘지_않습니다(
    field: str,
) -> None:
    body = deepcopy(SNAPSHOT)
    body["data"]["proposals"][0][field] = 2**63
    context, _ = _context(_reply(body))

    with pytest.raises(LiveContractError):
        await _snapshot(context)


async def test_apply_응답의_runId_자기보고를_신뢰하지_않습니다() -> None:
    context, _ = _context(_reply(apply_response(run_id=NOTE_ID)))

    with pytest.raises(LiveContractError):
        await context.apply_run(parse_tsid(NOTE_ID), run_key=RUN_KEY, payload=PAYLOAD)


async def test_apply_응답의_unknown_status는_계약_차단입니다() -> None:
    context, _ = _context(_reply(apply_response("UNKNOWN")))

    with pytest.raises(LiveContractError):
        await _apply(context)
