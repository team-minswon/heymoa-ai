from pathlib import Path

import httpx
import pytest
from benchmarks.datasets.card import load_card
from benchmarks.datasets.loading import load_sessions
from benchmarks.server.responses import note_id_of
from benchmarks.server.transport import build_transport

from heymoa.application.interfaces.live.errors import LiveSnapshotStoppedError
from heymoa.infrastructure.server.live_client import HttpLiveClient

ROOT = Path(__file__).resolve().parents[4] / "datasets"
SESSIONS = load_sessions(load_card("synthetic-meetings-2", root=ROOT), root=ROOT).sessions
DEPLOY = next(item for item in SESSIONS if item.session_id == "syn-deploy-01")
WINDOW_LINES = 40


def _client() -> HttpLiveClient:
    transport = build_transport(SESSIONS)
    return HttpLiveClient(
        httpx.AsyncClient(transport=transport, base_url="http://server"), WINDOW_LINES
    )


async def test_스냅숏을_읽어_배치가_선다() -> None:
    snapshot = await _client().load_snapshot(note_id_of(DEPLOY), from_sequence=1, to_sequence=3)
    assert len(snapshot.batch) == 3


async def test_앞_맥락을_배치_앞에서_가져온다() -> None:
    snapshot = await _client().load_snapshot(note_id_of(DEPLOY), from_sequence=4, to_sequence=6)
    assert [line.sequence for line in snapshot.window] == [1, 2, 3]


async def test_배치_구간이_요청과_같다() -> None:
    snapshot = await _client().load_snapshot(note_id_of(DEPLOY), from_sequence=2, to_sequence=4)
    assert (snapshot.from_sequence, snapshot.to_sequence) == (2, 4)


async def test_마지막_발화까지_읽으면_회의가_끝난_것이다() -> None:
    snapshot = await _client().load_snapshot(note_id_of(DEPLOY), from_sequence=1, to_sequence=6)
    assert snapshot.meeting_ended


async def test_없는_노트는_멈춤으로_끝난다() -> None:
    with pytest.raises(LiveSnapshotStoppedError):
        await _client().load_snapshot(
            note_id_of(DEPLOY).__class__(1), from_sequence=1, to_sequence=1
        )


async def test_모르는_경로는_404다() -> None:
    transport = build_transport(SESSIONS)
    async with httpx.AsyncClient(transport=transport, base_url="http://server") as client:
        assert (await client.get("/internal/v1/없는-경로")).status_code == 404
