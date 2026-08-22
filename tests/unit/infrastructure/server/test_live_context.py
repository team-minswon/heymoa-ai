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
    LiveSnapshotRequeryError,
    LiveSnapshotStoppedError,
    LiveUnknownApplyResultError,
)
from heymoa.domain.value_objects.live_context import CandidateKind
from heymoa.domain.value_objects.live_dispatch import ApplyStatus
from heymoa.infrastructure.server.auth import INTERNAL_TOKEN_HEADER
from tests.unit.infrastructure.server.live_context_fixtures import (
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
)
from tests.unit.infrastructure.server.live_context_fixtures import (
    context as _context,
)
from tests.unit.infrastructure.server.live_context_fixtures import (
    discover as _discover,
)
from tests.unit.infrastructure.server.live_context_fixtures import (
    reply as _reply,
)
from tests.unit.infrastructure.server.live_context_fixtures import (
    segments as _segments,
)
from tests.unit.infrastructure.server.live_context_fixtures import (
    snapshot_call as _snapshot,
)
from tests.unit.infrastructure.server.live_context_fixtures import (
    transport_error as _transport_error,
)


async def test_discovery_요청과_종료_경계를_그대로_옮깁니다() -> None:
    context, seen = _context(_reply(DISCOVERY))

    result = await context.discover()

    assert (seen[0].method, seen[0].url.path, seen[0].url.query) == (
        "GET",
        "/internal/v1/transcript-updates",
        b"",
    )
    assert seen[0].headers[INTERNAL_TOKEN_HEADER] == TOKEN
    assert (result[0].note_id.to_string(), result[0].boundary_sequence) == (NOTE_ID, 2)


async def test_discovery_종료_boundary는_maxSequence와_같아야_합니다() -> None:
    body = deepcopy(DISCOVERY)
    body["data"]["notes"][0]["boundarySequence"] = 1
    context, _ = _context(_reply(body))

    with pytest.raises(LiveContractError):
        await context.discover()


async def test_segments는_after만_보내고_maxSequence를_추정하지_않습니다() -> None:
    context, seen = _context(_reply(SEGMENTS))

    page = await context.segments(parse_tsid(NOTE_ID), after_sequence=1)

    assert (seen[0].method, seen[0].url.path, seen[0].url.query) == (
        "GET",
        f"/internal/v1/notes/{NOTE_ID}/transcript-segments",
        b"after=1",
    )
    assert not hasattr(page, "max_sequence")
    assert page.note_id.to_string() == NOTE_ID
    assert page.segments[0].finalized_at == datetime(2026, 8, 22, 1, 2, 3, 4000, tzinfo=UTC)


@pytest.mark.parametrize("finalized_at", ["2026-08-22T01:02:03Z", "2026-08-22T01:02:03.123456Z"])
async def test_segments의_finalizedAt은_일반_ISO_date_time을_받습니다(finalized_at: str) -> None:
    body = deepcopy(SEGMENTS)
    body["data"]["segments"][0]["finalizedAt"] = finalized_at
    context, _ = _context(_reply(body))

    page = await context.segments(parse_tsid(NOTE_ID), after_sequence=1)

    assert page.segments[0].finalized_at.tzinfo is not None


async def test_snapshot은_범위와_server가_만든_전체_snapshot을_옮깁니다() -> None:
    context, seen = _context(_reply(SNAPSHOT))

    snapshot = await context.snapshot(parse_tsid(NOTE_ID), from_sequence=2, to_sequence=2)

    assert (seen[0].url.path, seen[0].url.query) == (
        f"/internal/v1/notes/{NOTE_ID}/context-classification/snapshot",
        b"afterSequence=1&toSequence=2",
    )
    assert snapshot.batch[0].text == "배포 순서를 정했습니다."
    assert snapshot.candidates[0].kind is CandidateKind.DECISION
    assert snapshot.boundary_sequence == 2


async def test_apply는_canonical_bytes를_재직렬화하지_않고_content로_보냅니다() -> None:
    context, seen = _context(_reply(apply_response()))

    result = await context.apply(parse_tsid(NOTE_ID), run_key=parse_tsid(RUN_KEY), payload=PAYLOAD)

    assert (seen[0].method, seen[0].url.path) == (
        "PUT",
        f"/internal/v1/notes/{NOTE_ID}/context-classification/runs/{RUN_KEY}",
    )
    assert seen[0].headers["Content-Type"] == "application/json"
    assert seen[0].content == PAYLOAD
    assert result.status is ApplyStatus.APPLIED


@pytest.mark.parametrize(
    "status",
    ["APPLIED", "PARTIAL_RECORDED", "REJECTED_STALE", "REJECTED_OUTPUT"],
)
async def test_apply의_terminal_status를_손실_없이_보존합니다(status: str) -> None:
    context, _ = _context(_reply(apply_response(status)))

    result = await context.apply(parse_tsid(NOTE_ID), run_key=parse_tsid(RUN_KEY), payload=PAYLOAD)

    assert result.status.value == status


@pytest.mark.parametrize("status", [400, 404])
async def test_apply_400과_404는_계약_차단입니다(status: int) -> None:
    context, _ = _context(_reply(ERROR, status))

    with pytest.raises(LiveContractError):
        await context.apply(parse_tsid(NOTE_ID), run_key=parse_tsid(RUN_KEY), payload=PAYLOAD)


async def test_REJECTED_INVALID는_계약_차단입니다() -> None:
    context, _ = _context(_reply(apply_response("REJECTED_INVALID")))

    with pytest.raises(LiveContractError):
        await context.apply(parse_tsid(NOTE_ID), run_key=parse_tsid(RUN_KEY), payload=PAYLOAD)


@pytest.mark.parametrize("call", [_discover, _segments, _snapshot])
async def test_401은_모든_read_surface에서_인증_차단입니다(call: Call) -> None:
    context, _ = _context(_reply(ERROR, 401))

    with pytest.raises(LiveAuthError):
        await call(context)


@pytest.mark.parametrize(
    ("status", "error_type"),
    [(404, LiveSnapshotStoppedError), (409, LiveSnapshotRequeryError)],
)
async def test_snapshot_404와_409는_서로_다른_제어_신호입니다(
    status: int, error_type: type[Exception]
) -> None:
    context, _ = _context(_reply(ERROR, status))

    with pytest.raises(error_type):
        await _snapshot(context)


async def test_recovery_404는_같은_bytes_PUT을_허용하는_not_found입니다() -> None:
    context, seen = _context(_reply(ERROR, 404))

    result = await context.recover(parse_tsid(NOTE_ID), run_key=parse_tsid(RUN_KEY))

    assert result is None
    assert seen[0].method == "GET"


async def test_recovery는_terminal_결과와_정확한_path를_보존합니다() -> None:
    context, seen = _context(_reply(apply_response("PARTIAL_RECORDED")))

    result = await context.recover(parse_tsid(NOTE_ID), run_key=parse_tsid(RUN_KEY))

    assert result is not None
    assert result.status is ApplyStatus.PARTIAL_RECORDED
    assert (seen[0].method, seen[0].url.path, seen[0].url.query) == (
        "GET",
        f"/internal/v1/notes/{NOTE_ID}/context-classification/runs/{RUN_KEY}",
        b"",
    )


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


async def test_apply_connect_실패만_retryable입니다() -> None:
    context, _ = _context(_transport_error(httpx.ConnectError))

    with pytest.raises(LiveRetryableError):
        await context.apply(parse_tsid(NOTE_ID), run_key=parse_tsid(RUN_KEY), payload=PAYLOAD)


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
        await context.apply(parse_tsid(NOTE_ID), run_key=parse_tsid(RUN_KEY), payload=PAYLOAD)


@pytest.mark.parametrize("handler", [_reply(ERROR, 503), _transport_error(httpx.ReadError)])
async def test_recovery_일시_실패는_기존_상태를_유지하는_신호입니다(handler: Handler) -> None:
    context, _ = _context(handler)

    with pytest.raises(LiveRecoveryTransientError):
        await context.recover(parse_tsid(NOTE_ID), run_key=parse_tsid(RUN_KEY))


@pytest.mark.parametrize("surface", ["discovery", "segments", "snapshot"])
async def test_회의_종료와_boundary가_어긋나면_계약_차단입니다(surface: str) -> None:
    bodies = {
        "discovery": deepcopy(DISCOVERY),
        "segments": deepcopy(SEGMENTS),
        "snapshot": deepcopy(SNAPSHOT),
    }
    body = bodies[surface]
    data = body["data"]
    target = data["notes"][0] if surface == "discovery" else data
    target["meetingEnded"] = False
    call = {"discovery": _discover, "segments": _segments, "snapshot": _snapshot}[surface]
    context, _ = _context(_reply(body))

    with pytest.raises(LiveContractError):
        await call(context)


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
        await context.discover()


async def test_apply_응답의_runKey_자기보고를_신뢰하지_않습니다() -> None:
    context, _ = _context(_reply(apply_response(run_key=NOTE_ID)))

    with pytest.raises(LiveContractError):
        await context.apply(parse_tsid(NOTE_ID), run_key=parse_tsid(RUN_KEY), payload=PAYLOAD)
