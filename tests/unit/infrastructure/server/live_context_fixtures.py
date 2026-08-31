from collections.abc import Awaitable, Callable
from typing import Any

import httpx

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.infrastructure.server import INTERNAL_TOKEN_HEADER
from heymoa.infrastructure.server.live_context import HttpLiveContext
from tests.factories.policies import MAX_CONTEXT_SEGMENTS

NOTE_ID = "0K9GVJT2C4Q2A"
SEGMENT_ID = "0K9GVJT2C4Q2B"
CANDIDATE_ID = "0K9GVJT2C4Q2C"
RUN_KEY = "0K9GVJT2C4Q2D"
PAYLOAD_HASH = "a" * 64
SNAPSHOT_KEY = "b" * 64
TOKEN = "internal-token"  # noqa: S105
PAYLOAD = b'{"payloadHash":"' + PAYLOAD_HASH.encode() + b'","text":"\xe1\x84\x80\xe1\x85\xa1"}'
type Handler = Callable[[httpx.Request], httpx.Response]
type Call = Callable[[HttpLiveContext], Awaitable[object]]

SEGMENT: dict[str, Any] = {
    "segmentId": SEGMENT_ID,
    "sequence": 2,
    "text": "배포 순서를 정했습니다.",
    "startedAtMs": 1000,
    "endedAtMs": 2300,
    "finalizedAt": "2026-08-22T01:02:03.004Z",
    "speakerLabel": None,
}

DISCOVERY: dict[str, Any] = {
    "success": True,
    "data": {
        "notes": [
            {
                "noteId": NOTE_ID,
                "maxSequence": 2,
                "meetingEnded": True,
                "boundarySequence": 2,
            }
        ]
    },
    "error": None,
}

SEGMENTS: dict[str, Any] = {
    "success": True,
    "data": {
        "segments": [SEGMENT],
        "meetingEnded": True,
        "boundarySequence": 2,
    },
    "error": None,
}

SNAPSHOT: dict[str, Any] = {
    "success": True,
    "data": {
        "schemaVersion": 1,
        "snapshotKey": SNAPSHOT_KEY,
        "noteId": NOTE_ID,
        "meetingEnded": True,
        "maxSequence": 2,
        "boundarySequence": 2,
        "batch": {
            "fromSequence": 2,
            "toSequence": 2,
            "segments": [
                {
                    "segmentId": SEGMENT_ID,
                    "sequence": 2,
                    "text": "배포 순서를 정했습니다.",
                    "startedAtMs": 1500,
                    "endedAtMs": 3200,
                }
            ],
        },
        "beforeSequence": [
            {
                "segmentId": "0HZX2K7M9Q4AH",
                "sequence": 1,
                "text": "이전 배포 논의입니다.",
                "startedAtMs": 0,
                "endedAtMs": 1500,
            }
        ],
        "candidates": [
            {
                "candidateId": CANDIDATE_ID,
                "ordinal": 1,
                "revision": 1,
                "kind": "DECISION",
                "status": "OPEN",
                "closeReason": None,
                "content": "배포 순서를 정했습니다.",
                "createdSequence": 2,
                "lastEvidenceSequence": 2,
                "aiSemanticRevisionCount": 0,
            }
        ],
    },
    "error": None,
}


def apply_response(status: str = "APPLIED", *, run_key: str = RUN_KEY) -> dict[str, Any]:
    return {
        "success": True,
        "data": {
            "runKey": run_key,
            "payloadHash": PAYLOAD_HASH,
            "conflictingPayloadHash": None,
            "status": status,
            "appliedOperationCount": 1 if status == "APPLIED" else 0,
            "appliedSemanticUnitCount": 1 if status == "APPLIED" else 0,
            "appliedAt": "2026-08-22T01:02:04.005Z" if status == "APPLIED" else None,
        },
        "error": None,
    }


def error_response(code: str) -> dict[str, Any]:
    return {
        "success": False,
        "data": None,
        "error": {"code": code, "message": "실패했습니다.", "details": None},
    }


ERROR = error_response("FAILURE")


def context(handler: Handler) -> tuple[HttpLiveContext, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def capture(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    client = httpx.AsyncClient(
        transport=httpx.MockTransport(capture),
        base_url="http://server",
        headers={INTERNAL_TOKEN_HEADER: TOKEN},
    )
    return HttpLiveContext(client, MAX_CONTEXT_SEGMENTS), seen


def reply(body: dict[str, Any], status: int = 200) -> Handler:
    return lambda _: httpx.Response(status, json=body)


def transport_error(error_type: type[httpx.TransportError]) -> Handler:
    def handler(request: httpx.Request) -> httpx.Response:
        raise error_type("전송에 실패했습니다", request=request)

    return handler


def invalid_url(_: httpx.Request) -> httpx.Response:
    raise httpx.InvalidURL("URL 설정이 올바르지 않습니다")


async def discover(context: HttpLiveContext) -> object:
    return await context.discover()


async def segments(context: HttpLiveContext) -> object:
    return await context.segments(parse_tsid(NOTE_ID), after_sequence=1)


async def snapshot_call(context: HttpLiveContext) -> object:
    return await context.snapshot(parse_tsid(NOTE_ID), from_sequence=2, to_sequence=2)


async def apply_call(context: HttpLiveContext) -> object:
    return await context.apply(parse_tsid(NOTE_ID), run_key=RUN_KEY, payload=PAYLOAD)


async def recover(context: HttpLiveContext) -> object:
    return await context.recover(
        parse_tsid(NOTE_ID),
        run_key=RUN_KEY,
        expected_payload_hash=PAYLOAD_HASH,
    )
