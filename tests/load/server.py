"""부하 실험의 바깥 자리입니다. 서버와 모델만 대역이고 DB 는 진짜를 씁니다.

서버 자리는 발화를 실제 시각에 맞춰 풀어 주고 apply 를 곧바로 받습니다. 모델 자리는 지연만
흉내 냅니다 — 분류기는 운영처럼 질의 임베딩과 선별 조회(`measure_axes`)를 거친 뒤 모델 지연만큼
잡니다. 선별 조회가 cycle 안에서 연결을 하나 더 쓰기 때문입니다.

프로세스마다 원장이 따로라 서로의 명제를 모릅니다. 연결 병목을 재는 데는 명제 내용이 상관없습니다.

대역 넷은 한 조립에 같이 꽂히고 같이 바뀌어서 한 파일에 둡니다.
"""

import random
from collections.abc import Mapping, Sequence
from dataclasses import replace
from datetime import UTC, datetime, timedelta

import anyio

from heymoa.application.dto.json_value import JsonValue
from heymoa.application.dto.live import ClassificationResult, LiveSnapshot
from heymoa.application.dto.live.dispatch import ApplyResult, MeetingDiscovery
from heymoa.application.dto.live.segments import CommittedSegment, SegmentPage
from heymoa.application.identifiers.tsid import Tsid
from heymoa.application.interfaces.live.classifier import ContextClassifier
from heymoa.application.interfaces.live.judge import JudgeQuestion, PropositionJudge
from heymoa.application.interfaces.live.runs import LiveRuns
from heymoa.application.interfaces.live.source import LiveSource
from heymoa.application.interfaces.proposal_index import ShortlistIndex, ShortlistProbe
from heymoa.domain.value_objects.live_dispatch import ApplyStatus
from heymoa.infrastructure.persistence.search.embeddings import DIMENSIONS
from tests.load.sessions import (
    CLASSIFIER_DELAY,
    EMBEDDING_DELAY_SECONDS,
    JUDGE_DELAY_SECONDS,
    Session,
)
from tests.replay.cli import FakeClassifier
from tests.replay.lane import _Writer
from tests.replay.ledger import ReplayLedger
from tests.replay.session import _WINDOW_SEGMENTS, _segment

__all__ = ["LoadClassifier", "LoadJudge", "LoadServer", "LoadVectors"]

_PAGE_LIMIT = 500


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

    def arrived(self) -> tuple[CommittedSegment, ...]:
        now = datetime.now(UTC)
        return tuple(item for item in self.committed if item.finalized_at <= now)


class LoadServer(LiveSource, LiveRuns):
    """여러 회의를 한꺼번에 여는 서버 자리입니다. 회의는 실행 동안 끝나지 않습니다."""

    def __init__(self, sessions: Sequence[Session], started: datetime, text: str) -> None:
        self._meetings = {session.note_id: _Meeting(session, started, text) for session in sessions}
        self.writer = _Writer()
        self._runs: dict[str, ApplyResult] = {}

    async def discover_meetings(
        self, following: tuple[Tsid, ...] = ()
    ) -> tuple[MeetingDiscovery, ...]:
        return tuple(
            MeetingDiscovery(meeting.note_id, False, len(meeting.arrived()), None)
            for meeting in self._meetings.values()
        )

    async def load_segments(self, note_id: Tsid, *, after_sequence: int) -> SegmentPage:
        arrived = self._meetings[note_id].arrived()
        segments = tuple(item for item in arrived if item.sequence > after_sequence)
        return SegmentPage(note_id, False, None, segments[:_PAGE_LIMIT])

    async def load_snapshot(
        self, note_id: Tsid, *, from_sequence: int, to_sequence: int
    ) -> LiveSnapshot:
        meeting = self._meetings[note_id]
        arrived = meeting.arrived()
        before = tuple(item for item in arrived if item.sequence < from_sequence)
        before = before[-_WINDOW_SEGMENTS:]
        return LiveSnapshot(
            note_id=note_id,
            meeting_ended=False,
            max_sequence=len(arrived),
            boundary_sequence=None,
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
    """운영 분류기의 DB 사용(선별 조회)과 모델 지연을 흉내 냅니다. 명제는 재생 대역이 냅니다."""

    def __init__(self, index: ShortlistIndex, vectors: LoadVectors, rng: random.Random) -> None:
        self._index = index
        self._vectors = vectors
        self._rng = rng
        self._fake = FakeClassifier()

    async def classify(self, snapshot: LiveSnapshot, *, run_key: str) -> ClassificationResult:
        query = " ".join(line.text for line in snapshot.batch)
        embedding = tuple(await self._vectors.aembed_query(query))
        await self._index.measure_axes(ShortlistProbe(snapshot.note_id, query, embedding))
        await anyio.sleep(CLASSIFIER_DELAY.sample(self._rng))
        return await self._fake(snapshot)


class LoadJudge(PropositionJudge):
    """Jev 자리입니다. 지연만 흉내 내고 전부 통과시킵니다."""

    async def score(
        self, state: Mapping[str, JsonValue], questions: Sequence[JudgeQuestion]
    ) -> Mapping[str, float]:
        await anyio.sleep(JUDGE_DELAY_SECONDS)
        return {question.key: 1.0 for question in questions}
