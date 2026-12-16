import json
from typing import Any

import httpx
import pytest

from heymoa.application.identifiers.tsid import parse_tsid
from heymoa.application.interfaces.relations import (
    RelationLedgerAuthError,
    RelationLedgerError,
    RelationLedgerRejectedError,
)
from heymoa.domain.value_objects.language import Language
from heymoa.domain.value_objects.relations.lifecycle import (
    Actor,
    RelationEdgeVo,
    RelationEventType,
    RelationEventVo,
    RelationOriginVo,
)
from heymoa.infrastructure.policies.loading import load_policies
from heymoa.infrastructure.server.relation_ledger import HttpRelationLedger

_NOTE = parse_tsid("0K9GVJT2C4Q2A")
_CYCLE = parse_tsid("0K9GVJT2C4Q2E")
_SOURCE = "0K9GVJT2C4Q2B"
_TARGET = "0K9GVJT2C4Q2C"
_EDGE = RelationEdgeVo(_SOURCE, _TARGET, "SUPPORTS")
_ASSERTED = RelationEventVo(RelationEventType.ASSERTED, _EDGE, Actor.AI, 1, 2, "utterance-1")
_WIRE: dict[str, Any] = {
    "sequence": 1,
    "type": "ASSERTED",
    "actor": "AI",
    "source": {"proposalId": _SOURCE, "revision": 1},
    "target": {"proposalId": _TARGET, "revision": 2},
    "kind": "SUPPORTS",
    "definitionVersion": 1,
    "label": "뒷받침",
    "reason": "utterance-1",
    "origin": None,
}


def _ledger(handler: object) -> HttpRelationLedger:
    transport = httpx.MockTransport(handler)  # type: ignore[arg-type]
    return HttpRelationLedger(
        httpx.AsyncClient(transport=transport, base_url="http://server"),
        {language: load_policies(language=language).relations for language in Language},
    )


def _ok(data: dict[str, Any]) -> httpx.Response:
    return httpx.Response(200, json={"success": True, "data": data, "error": None})


def _history(*events: dict[str, Any], next_since: int | None = None) -> httpx.Response:
    return _ok({"events": list(events), "nextSince": next_since})


def _results(*results: dict[str, Any]) -> httpx.Response:
    return _ok({"results": list(results)})


_APPLIED: dict[str, Any] = {"status": "APPLIED", "sequence": 1, "reason": None}


async def test_이력을_사건으로_읽습니다() -> None:
    ledger = _ledger(lambda request: _history(_WIRE))
    assert await ledger.find_all_by_note_id(_NOTE) == (_ASSERTED,)


_ORIGIN = RelationOriginVo(RelationEdgeVo(_SOURCE, "0K9GVJT2C4Q2D", "SUPPORTS"), 1, 3)
_ORIGIN_WIRE = {
    "source": {"proposalId": _SOURCE, "revision": 1},
    "target": {"proposalId": "0K9GVJT2C4Q2D", "revision": 3},
    "kind": "SUPPORTS",
}


async def test_옮겨_온_관계의_원래_끝점을_읽습니다() -> None:
    ledger = _ledger(lambda request: _history({**_WIRE, "origin": _ORIGIN_WIRE}))
    events = await ledger.find_all_by_note_id(_NOTE)
    assert events[0].origin == _ORIGIN


async def test_옮겨_온_관계의_원래_끝점을_판과_함께_보냅니다() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return _results(_APPLIED)

    moved = RelationEventVo(
        RelationEventType.ASSERTED, _EDGE, Actor.AI, 1, 2, "MERGED", origin=_ORIGIN
    )
    await _ledger(handler).save_all(_NOTE, _CYCLE, [moved], Language.KO)

    assert sent[0]["events"][0]["origin"] == _ORIGIN_WIRE


async def test_읽을_수_없는_응답은_이력_오류입니다() -> None:
    with pytest.raises(RelationLedgerError):
        await _ledger(lambda request: httpx.Response(200, content=b"{}")).find_all_by_note_id(_NOTE)


async def test_전송이_실패하면_이력_오류입니다() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("끊김")

    with pytest.raises(RelationLedgerError):
        await _ledger(handler).find_all_by_note_id(_NOTE)


class _Server:
    """받은 GET 의 `since` 를 적고, 그 뒤 순번의 사건을 한 쪽에 `page` 건씩 돌려줍니다."""

    def __init__(self, *events: dict[str, Any], page: int = 100) -> None:
        self.events = list(events)
        self.sinces: list[int] = []
        self._page = page

    def __call__(self, request: httpx.Request) -> httpx.Response:
        since = int(request.url.params["since"])
        self.sinces.append(since)
        later = [event for event in self.events if event["sequence"] > since]
        shown = later[: self._page]
        more = len(later) > self._page
        return _history(*shown, next_since=shown[-1]["sequence"] if more else None)


async def test_처음_읽을_때는_처음부터_받습니다() -> None:
    server = _Server(_WIRE)
    await _ledger(server).find_all_by_note_id(_NOTE)
    assert server.sinces == [0]


async def test_다음에는_마지막으로_받은_순번_뒤부터_받습니다() -> None:
    """cycle 마다 회의의 이력 전체를 받으면 회의 전체로 제곱에 비례합니다."""
    server = _Server(_WIRE)
    ledger = _ledger(server)
    await ledger.find_all_by_note_id(_NOTE)

    await ledger.find_all_by_note_id(_NOTE)

    assert server.sinces == [0, 1]


async def test_이어_받은_사건을_기억한_이력_뒤에_붙입니다() -> None:
    server = _Server(_WIRE)
    ledger = _ledger(server)
    await ledger.find_all_by_note_id(_NOTE)
    server.events.append({**_WIRE, "sequence": 2, "type": "WITHDRAWN", "reason": "utterance-2"})

    history = await ledger.find_all_by_note_id(_NOTE)

    assert [event.type for event in history] == [
        RelationEventType.ASSERTED,
        RelationEventType.WITHDRAWN,
    ]


async def test_읽기에_실패하면_다음에는_처음부터_받습니다() -> None:
    """실패한 읽기 뒤의 기억은 믿지 않습니다."""
    server = _Server(_WIRE)
    calls = 0

    def flaky(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if calls == 2:
            server.sinces.append(int(request.url.params["since"]))
            return httpx.Response(503)
        return server(request)

    ledger = _ledger(flaky)
    await ledger.find_all_by_note_id(_NOTE)
    with pytest.raises(RelationLedgerError):
        await ledger.find_all_by_note_id(_NOTE)

    await ledger.find_all_by_note_id(_NOTE)

    assert server.sinces == [0, 1, 0]


async def test_다음_쪽이_있으면_이어_받습니다() -> None:
    server = _Server(_WIRE, {**_WIRE, "sequence": 2, "type": "WITHDRAWN"}, page=1)
    history = await _ledger(server).find_all_by_note_id(_NOTE)
    assert len(history) == 2


async def test_다음_쪽_순번이_뒤로_가면_이력_오류입니다() -> None:
    """같은 쪽을 끝없이 다시 받지 않습니다."""
    ledger = _ledger(lambda request: _history(_WIRE, next_since=0))
    with pytest.raises(RelationLedgerError):
        await ledger.find_all_by_note_id(_NOTE)


async def test_바퀴_식별자를_멱등_키로_보냅니다() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return _results(_APPLIED)

    await _ledger(handler).save_all(_NOTE, _CYCLE, [_ASSERTED], Language.KO)

    assert sent[0]["cycleKey"] == "0K9GVJT2C4Q2E"


async def test_사건에_관계_정의의_이름과_버전을_실어_보냅니다() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return _results(_APPLIED)

    await _ledger(handler).save_all(_NOTE, _CYCLE, [_ASSERTED], Language.KO)

    rule = load_policies().relations.rule("SUPPORTS")
    event = sent[0]["events"][0]
    assert (event["label"], event["definitionVersion"]) == (rule.label, rule.version)


async def test_영어_회의의_사건에는_영어_라벨을_실어_보냅니다() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return _results(_APPLIED)

    await _ledger(handler).save_all(_NOTE, _CYCLE, [_ASSERTED], Language.EN)

    assert sent[0]["events"][0]["label"] == "Basis for decision"


async def test_사건의_끝점은_명제와_판으로_보냅니다() -> None:
    sent: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return _results(_APPLIED)

    await _ledger(handler).save_all(_NOTE, _CYCLE, [_ASSERTED], Language.KO)

    event = sent[0]["events"][0]
    assert (event["source"], event["target"]) == (
        {"proposalId": _SOURCE, "revision": 1},
        {"proposalId": _TARGET, "revision": 2},
    )


async def test_사건마다_거절_사유를_돌려줍니다() -> None:
    rejected = {"status": "REJECTED", "sequence": None, "reason": "UNKNOWN_REVISION"}
    ledger = _ledger(lambda request: _results(_APPLIED, rejected))

    results = await ledger.save_all(_NOTE, _CYCLE, [_ASSERTED, _ASSERTED], Language.KO)

    assert results == (None, "UNKNOWN_REVISION")


async def test_결과_수가_보낸_사건_수와_다르면_이력_오류입니다() -> None:
    ledger = _ledger(lambda request: _results(_APPLIED))
    with pytest.raises(RelationLedgerError):
        await ledger.save_all(_NOTE, _CYCLE, [_ASSERTED, _ASSERTED], Language.KO)


async def test_덧붙이기를_거절하면_이력_오류입니다() -> None:
    with pytest.raises(RelationLedgerError):
        await _ledger(lambda request: httpx.Response(503)).save_all(
            _NOTE, _CYCLE, [_ASSERTED], Language.KO
        )


async def test_정책에_없는_관계는_보내지_않고_거절로_올립니다() -> None:
    """다시 보내도 같으므로 다시 하지 않습니다."""
    unknown = RelationEventVo(
        RelationEventType.INVALIDATED, RelationEdgeVo(_SOURCE, _TARGET, "GONE"), Actor.AI, 1, 2
    )
    with pytest.raises(RelationLedgerRejectedError):
        await _ledger(lambda request: _results(_APPLIED)).save_all(
            _NOTE, _CYCLE, [unknown], Language.KO
        )


@pytest.mark.parametrize("status", [400, 404])
async def test_요청을_받지_않는_응답은_거절로_올립니다(status: int) -> None:
    with pytest.raises(RelationLedgerRejectedError):
        await _ledger(lambda request: httpx.Response(status)).save_all(
            _NOTE, _CYCLE, [_ASSERTED], Language.KO
        )


@pytest.mark.parametrize("status", [401, 408, 429, 500, 503])
async def test_다시_하면_될_수_있는_응답은_거절로_올리지_않습니다(status: int) -> None:
    """401 은 내부 토큰 설정이라 고치면 같은 요청이 통과합니다. 버리면 그 사이 관계를 잃습니다."""
    with pytest.raises(RelationLedgerError) as raised:
        await _ledger(lambda request: httpx.Response(status)).find_all_by_note_id(_NOTE)
    assert not isinstance(raised.value, RelationLedgerRejectedError)


async def test_빈_묶음은_보내지_않습니다() -> None:
    """서버는 빈 묶음을 400 으로 거절합니다."""
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return _results()

    assert (await _ledger(handler).save_all(_NOTE, _CYCLE, [], Language.KO), sent) == ((), [])


async def test_원장이_받지_않는_사건_종류가_섞이면_보내지_않고_거절로_올립니다() -> None:
    """서버는 묶음 전체를 400 으로 거절합니다. 보내기 전에 막습니다."""
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return _results(_APPLIED)

    rejudged = RelationEventVo(RelationEventType.REJUDGED, _EDGE, Actor.AI, 1, 2)
    with pytest.raises(RelationLedgerRejectedError):
        await _ledger(handler).save_all(_NOTE, _CYCLE, [rejudged], Language.KO)
    assert sent == []


@pytest.mark.parametrize(
    "broken",
    [
        {"type": "SOMETHING"},
        {"actor": "ROBOT"},
        {"source": {"proposalId": _SOURCE, "revision": 0}},
        {
            "origin": {
                "source": {"proposalId": _SOURCE, "revision": 0},
                "target": {"proposalId": _TARGET, "revision": 1},
                "kind": "SUPPORTS",
            }
        },
    ],
)
async def test_읽지_못하는_사건은_빼고_센다(broken: dict[str, Any]) -> None:
    """한 사건 때문에 그 회의의 관계를 영영 못 읽지 않게 합니다."""
    bad = {**_WIRE, "sequence": 2, **broken}
    ledger = _ledger(lambda request: _history(_WIRE, bad))

    history = await ledger.find_history_by_note_id(_NOTE)

    assert (history.events, history.dropped) == ((_ASSERTED,), 1)


async def test_뺀_사건_뒤부터_이어_받습니다() -> None:
    """읽지 못한 사건을 다시 받으며 매번 세지 않습니다."""
    server = _Server(_WIRE, {**_WIRE, "sequence": 2, "type": "SOMETHING"})
    ledger = _ledger(server)
    await ledger.find_history_by_note_id(_NOTE)

    await ledger.find_history_by_note_id(_NOTE)

    assert server.sinces == [0, 2]


async def test_내부_토큰이_거절되면_인증_오류로_올립니다() -> None:
    """일시 장애처럼 다시 돌되, 설정을 고쳐야 풀리는 것이라 따로 드러냅니다."""
    with pytest.raises(RelationLedgerAuthError):
        await _ledger(lambda request: httpx.Response(401)).find_all_by_note_id(_NOTE)
