"""부하 실험의 바깥 자리입니다. 서버와 모델만 대역이고 DB 는 진짜를 씁니다.

서버 자리는 발화를 실제 시각에 맞춰 풀어 주고 apply 를 곧바로 받습니다. 모델 자리는 지연만
흉내 냅니다 — 분류기는 운영처럼 질의 임베딩과 선별 조회(`measure_axes`)를 거친 뒤 모델 지연만큼
잡니다. 선별 조회가 cycle 안에서 연결을 하나 더 쓰기 때문입니다.

프로세스마다 원장이 따로라 서로의 명제를 모릅니다. 연결 병목을 재는 데는 명제 내용이 상관없습니다.

관계를 켠 조건에서는 관계 판정과 관계 이력도 대역입니다. 이력은 서버 relation-events 를 흉내 내는
HTTP 자리라 운영 어댑터(`HttpRelationLedger`)의 기억·증분 동작을 그대로 거칩니다. 이력도 프로세스마다
따로라, 회의가 다른 프로세스로 넘어가면 그 프로세스의 이력에서 이어 갑니다.

대역들은 한 조립에 같이 꽂히고 같이 바뀌어서 한 파일에 둡니다.
"""

import json
import random
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import anyio
import httpx

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.dto.live import ClassificationResult, LiveSnapshot
from heymoa.application.dto.live.dispatch import ApplyResult, MeetingDiscovery
from heymoa.application.dto.live.segments import CommittedSegment, SegmentPage
from heymoa.application.dto.relations import RelationQuery
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.judge import JudgeQuestion, PropositionJudge
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.live.source import LiveSource
from heymoa.application.interfaces.proposal_index import ShortlistIndex, ShortlistProbe
from heymoa.application.interfaces.relations import RelationJudge
from heymoa.domain.value_objects.live_dispatch import ApplyStatus
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.persistence.search.embeddings import DIMENSIONS
from tests.load.sessions import (
    CLASSIFIER_DELAY,
    EMBEDDING_DELAY_SECONDS,
    JUDGE_DELAY_SECONDS,
    LEDGER_DELAY_SECONDS,
    RELATION_DELAY,
    Session,
)
from tests.replay.cli import FakeClassifier
from tests.replay.lane import _Writer
from tests.replay.ledger import ReplayLedger
from tests.replay.session import _WINDOW_SEGMENTS, _segment

__all__ = [
    "LoadClassifier",
    "LoadJudge",
    "LoadRelationEvents",
    "LoadRelationJudge",
    "LoadServer",
    "LoadVectors",
]

_PAGE_LIMIT = 500
_RELATED_SHARE = 0.1
"""관계 판정 대역이 후보 하나를 관계로 답할 확률입니다. 이력이 cycle 마다 조금씩 자랍니다."""


class _Meeting:
    def __init__(self, session: Session, started: datetime, text: str) -> None:
        self.note_id = session.note_id
        self.committed = tuple(
            CommittedSegment(
                # 프로세스끼리 같은 발화가 같은 id 여야 전사 단위 행이 한 벌로 섭니다.
                Tsid((session.note_id.number << 16) | sequence),
                sequence,
                text,
                started + timedelta(seconds=offset),
            )
            for sequence, offset in enumerate(session.offsets, start=1)
        )
        self.ledger = ReplayLedger(session.note_id)
        self._ends_at = (
            None if session.ends_at is None else started + timedelta(seconds=session.ends_at)
        )

    @property
    def boundary(self) -> int | None:
        """끝났으면 마지막 발화 번호입니다."""
        if self._ends_at is None or datetime.now(UTC) < self._ends_at:
            return None
        return len(self.committed)

    def arrived(self) -> tuple[CommittedSegment, ...]:
        now = datetime.now(UTC)
        return tuple(item for item in self.committed if item.finalized_at <= now)


class LoadServer(LiveSource, LiveRuns):
    """여러 회의를 한꺼번에 여는 서버 자리입니다. 끝나는 회의는 `Session.ends_at` 에 끝납니다."""

    def __init__(self, sessions: Sequence[Session], started: datetime, text: str) -> None:
        self._meetings = {session.note_id: _Meeting(session, started, text) for session in sessions}
        self.writer = _Writer()
        self._runs: dict[str, ApplyResult] = {}

    async def discover_meetings(
        self, following: tuple[Tsid, ...] = ()
    ) -> tuple[MeetingDiscovery, ...]:
        discovered = []
        for meeting in self._meetings.values():
            boundary = meeting.boundary
            listed = len(meeting.arrived()) if boundary is None else boundary
            discovered.append(
                MeetingDiscovery(meeting.note_id, boundary is not None, listed, boundary)
            )
        return tuple(discovered)

    async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPage:
        meeting = self._meetings[note_id]
        boundary = meeting.boundary
        arrived = meeting.committed if boundary is not None else meeting.arrived()
        segments = tuple(item for item in arrived if item.sequence > after_sequence)
        return SegmentPage(note_id, boundary is not None, boundary, segments[:_PAGE_LIMIT])

    async def load_snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> LiveSnapshot:
        meeting = self._meetings[note_id]
        boundary = meeting.boundary
        arrived = meeting.committed if boundary is not None else meeting.arrived()
        before = tuple(item for item in arrived if item.sequence < from_sequence)
        before = before[-_WINDOW_SEGMENTS:]
        return LiveSnapshot(
            note_id=note_id,
            meeting_ended=boundary is not None,
            max_sequence=len(arrived),
            boundary_sequence=boundary,
            from_sequence=from_sequence,
            to_sequence=to_sequence,
            context_from_sequence=before[0].sequence if before else None,
            window=tuple(_segment(item) for item in before),
            batch=tuple(
                _segment(item) for item in arrived if from_sequence <= item.sequence <= to_sequence
            ),
            proposals=meeting.ledger.open_candidates,
        )

    async def load_batch_snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> LiveSnapshot:
        snapshot = await self.load_snapshot(
            note_id, from_sequence=from_sequence, to_sequence=to_sequence
        )
        return replace(snapshot, window=(), context_from_sequence=None)

    async def apply_run(self, note_id: Tsid, *, run_key: str, payload: bytes) -> ApplyResult:
        from_sequence, result = self.writer.pending.pop(payload.decode())
        self._meetings[note_id].ledger.apply(result.changes, from_sequence=from_sequence)
        applied = ApplyResult(ApplyStatus.APPLIED)
        self._runs[run_key] = applied
        return applied

    async def recover_run(self, note_id: Tsid, *, run_key: str) -> ApplyResult | None:
        return self._runs.get(run_key)


class LoadVectors:
    """임베딩 자리입니다. 지연만 흉내 내고 같은 벡터를 돌려줍니다."""

    model = "load-fake"

    async def aembed_documents(self, texts: list[str]) -> list[list[float]]:
        await anyio.sleep(EMBEDDING_DELAY_SECONDS)
        return [[0.01] * DIMENSIONS for _ in texts]

    async def aembed_query(self, text: str) -> list[float]:
        (vector,) = await self.aembed_documents([text])
        return vector


class LoadClassifier(ContextClassifier):
    """운영 분류기의 DB 사용(선별 조회)과 모델 지연을 흉내 냅니다. 명제는 재생 대역이 냅니다.

    cycle 마다 명제 하나를 세우고 종류는 무작위입니다. 관계 단계는 도착 명제마다 한 호출이라,
    종류가 몇 개로 쏠리면 물을 관계가 없어 관계 부하가 안 생깁니다.
    """

    def __init__(self, index: ShortlistIndex, vectors: LoadVectors, rng: random.Random) -> None:
        self._index = index
        self._vectors = vectors
        self._rng = rng
        self._fake = FakeClassifier(create_every=1)
        self.asked: list[tuple[int, int, int]] = []
        """모델을 부른 배치입니다(회의, 첫 줄, 끝 줄). 프로세스끼리 겹쳐 부른 것을 셉니다."""

    async def classify(self, snapshot: LiveSnapshot, *, run_key: str) -> ClassificationResult:
        self.asked.append((snapshot.note_id.number, snapshot.from_sequence, snapshot.to_sequence))
        query = " ".join(line.text for line in snapshot.batch)
        embedding = tuple(await self._vectors.aembed_query(query))
        await self._index.measure_axes(ShortlistProbe(snapshot.note_id, query, embedding))
        await anyio.sleep(CLASSIFIER_DELAY.sample(self._rng))
        result = await self._fake(snapshot)
        kind = self._rng.choice(tuple(ProposalKind))
        return replace(result, changes=tuple(replace(c, kind=kind) for c in result.changes))


class LoadJudge(PropositionJudge):
    """Jev 자리입니다. 지연만 흉내 내고 전부 통과시킵니다."""

    async def score(
        self, state: Mapping[str, JsonValue], questions: Sequence[JudgeQuestion]
    ) -> Mapping[str, float]:
        await anyio.sleep(JUDGE_DELAY_SECONDS)
        return {question.key: 1.0 for question in questions}


class LoadRelationJudge(RelationJudge):
    """관계 판정(Jev) 자리입니다. 도착마다 한 호출의 지연을 두고 후보 일부를 관계로 답합니다."""

    def __init__(self, rng: random.Random) -> None:
        self._rng = rng

    async def judge_relations(self, query: RelationQuery) -> Mapping[str, Sequence[int]]:
        await anyio.sleep(RELATION_DELAY.sample(self._rng))
        return {
            question.relation: [
                number
                for number in range(1, len(question.candidates) + 1)
                if self._rng.random() < _RELATED_SHARE
            ]
            for question in query.questions
        }


class LoadRelationEvents:
    """서버 relation-events 자리입니다. GET 은 이력 전체, POST 는 길이를 맞춰 보고 덧붙인 전체를 줍니다.

    `gets` 는 이력 전체를 받은 횟수입니다. 운영 어댑터의 기억이 도는지를 이것으로 봅니다.
    """

    def __init__(self) -> None:
        self._histories: dict[str, list[dict[str, object]]] = {}
        self.gets = 0
        self.posts = 0

    async def __call__(self, request: httpx.Request) -> httpx.Response:
        await anyio.sleep(LEDGER_DELAY_SECONDS)
        history = self._histories.setdefault(request.url.path, [])
        if request.method == "GET":
            self.gets += 1
            return _events(history)
        self.posts += 1
        body = json.loads(request.content)
        if body["expectedRelationEventCount"] != len(history):
            return httpx.Response(
                409,
                json={
                    "success": False,
                    "data": None,
                    "error": {
                        "code": "RELATION_EVENT_HISTORY_STALE",
                        "message": "",
                        "details": None,
                    },
                },
            )
        history += body["events"]
        return _events(history)


def _events(history: list[dict[str, object]]) -> httpx.Response:
    return httpx.Response(200, json={"success": True, "data": history, "error": None})
