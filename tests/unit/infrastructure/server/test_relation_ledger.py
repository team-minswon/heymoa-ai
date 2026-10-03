import json
from typing import Any

import httpx
import pytest

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.relations import (
    RelationLedgerConflictError,
    RelationLedgerError,
)
from heymoa.domain.value_objects.relation_lifecycle import (
    Actor,
    RelationEdgeVo,
    RelationEventType,
    RelationEventVo,
)
from heymoa.infrastructure.server.relation_ledger import HttpRelationLedger

_NOTE = parse_tsid("0K9GVJT2C4Q2A")
_SOURCE = "0K9GVJT2C4Q2B"
_TARGET = "0K9GVJT2C4Q2C"
_EDGE = RelationEdgeVo(_SOURCE, _TARGET, "SUPPORTS")
_WIRE: dict[str, Any] = {
    "type": "ASSERTED",
    "actor": "AI",
    "kind": "SUPPORTS",
    "sourceProposalId": _SOURCE,
    "sourceRevision": 1,
    "targetProposalId": _TARGET,
    "targetRevision": 2,
    "reason": "utterance-1",
    "keep": True,
    "originSourceProposalId": None,
    "originTargetProposalId": None,
    "originKind": None,
    "createdAt": "2026-09-18T01:02:03Z",
}


def _ledger(handler: object) -> HttpRelationLedger:
    transport = httpx.MockTransport(handler)  # type: ignore[arg-type]
    return HttpRelationLedger(httpx.AsyncClient(transport=transport, base_url="http://server"))


def _history(*events: dict[str, Any]) -> httpx.Response:
    return httpx.Response(200, json={"success": True, "data": list(events), "error": None})


async def test_이력을_사건으로_읽습니다() -> None:
    ledger = _ledger(lambda request: _history(_WIRE))
    assert await ledger.find_all_by_note_id(_NOTE) == (
        RelationEventVo(RelationEventType.ASSERTED, _EDGE, Actor.AI, 1, 2, "utterance-1"),
    )


async def test_옮겨_온_관계의_원래_끝점을_읽습니다() -> None:
    moved = {
        **_WIRE,
        "originSourceProposalId": _SOURCE,
        "originTargetProposalId": "0K9GVJT2C4Q2D",
        "originKind": "SUPPORTS",
    }
    ledger = _ledger(lambda request: _history(moved))
    events = await ledger.find_all_by_note_id(_NOTE)
    assert events[0].origin == RelationEdgeVo(_SOURCE, "0K9GVJT2C4Q2D", "SUPPORTS")


async def test_사건을_읽은_이력_길이와_함께_보냅니다() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return _history(_WIRE)

    await _ledger(handler).save_all(
        _NOTE,
        3,
        [RelationEventVo(RelationEventType.ASSERTED, _EDGE, Actor.AI, 1, 2, "utterance-1")],
    )
    assert (sent[0]["expectedRelationEventCount"], sent[0]["events"][0]["kind"]) == (3, "SUPPORTS")


async def test_이력이_늘었다는_거절은_충돌로_옮깁니다() -> None:
    stale = httpx.Response(
        409,
        json={
            "success": False,
            "data": None,
            "error": {"code": "RELATION_EVENT_HISTORY_STALE", "message": "stale", "details": None},
        },
    )
    with pytest.raises(RelationLedgerConflictError):
        await _ledger(lambda request: stale).save_all(_NOTE, 0, [])


async def test_읽을_수_없는_응답은_이력_오류입니다() -> None:
    with pytest.raises(RelationLedgerError):
        await _ledger(lambda request: httpx.Response(200, content=b"{}")).find_all_by_note_id(_NOTE)


async def test_전송이_실패하면_이력_오류입니다() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("끊김")

    with pytest.raises(RelationLedgerError):
        await _ledger(handler).find_all_by_note_id(_NOTE)


class _Server:
    """GET 과 POST 를 따로 세고, 정해 둔 응답을 돌려줍니다."""

    def __init__(self, post: httpx.Response | None = None) -> None:
        self.gets = 0
        self._post = post or _history(_WIRE, _WIRE)

    def __call__(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            self.gets += 1
            return _history(_WIRE)
        return self._post


_ASSERTED = RelationEventVo(RelationEventType.ASSERTED, _EDGE, Actor.AI, 1, 2, "utterance-1")


async def test_한_번_읽은_이력은_다시_받지_않습니다() -> None:
    """cycle 마다 회의의 이력 전체를 받으면 회의 전체로 제곱에 비례합니다."""
    server = _Server()
    ledger = _ledger(server)

    await ledger.find_all_by_note_id(_NOTE)
    await ledger.find_all_by_note_id(_NOTE)

    assert server.gets == 1


async def test_덧붙인_뒤에는_서버가_돌려준_이력을_씁니다() -> None:
    """덧붙이기 응답이 이어 붙인 뒤의 이력 전체라 다시 받지 않아도 됩니다."""
    server = _Server()
    ledger = _ledger(server)
    await ledger.find_all_by_note_id(_NOTE)
    await ledger.save_all(_NOTE, 1, [_ASSERTED])

    history = await ledger.find_all_by_note_id(_NOTE)

    assert (server.gets, len(history)) == (1, 2)


async def test_길이가_어긋나면_다음에_이력_전체를_다시_받습니다() -> None:
    """사람이나 다른 인스턴스가 그사이 덧붙였습니다. 기억한 이력은 낡았습니다."""
    stale = httpx.Response(
        409,
        json={
            "success": False,
            "data": None,
            "error": {"code": "RELATION_EVENT_HISTORY_STALE", "message": "stale", "details": None},
        },
    )
    server = _Server(stale)
    ledger = _ledger(server)
    await ledger.find_all_by_note_id(_NOTE)
    with pytest.raises(RelationLedgerConflictError):
        await ledger.save_all(_NOTE, 1, [_ASSERTED])

    await ledger.find_all_by_note_id(_NOTE)

    assert server.gets == 2


async def test_덧붙이기가_실패하면_다음에_이력_전체를_다시_받습니다() -> None:
    """서버에 들어갔는지 모릅니다. 기억한 이력을 믿지 않습니다."""
    server = _Server(httpx.Response(503))
    ledger = _ledger(server)
    await ledger.find_all_by_note_id(_NOTE)
    with pytest.raises(RelationLedgerError):
        await ledger.save_all(_NOTE, 1, [_ASSERTED])

    await ledger.find_all_by_note_id(_NOTE)

    assert server.gets == 2
