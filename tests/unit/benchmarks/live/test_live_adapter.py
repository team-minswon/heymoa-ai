"""실시간 adapter 가 원장을 쌓아 다음 배치에 싣는지, 목 서버와 제품 wire 파싱을 지나 봅니다.

대본은 스냅숏에 명제가 없으면 배치 첫 줄로 세우고, 있으면 첫 명제를 재확인합니다.
"""

import pytest

from benchmarks.datasets.loading import TranscriptSession
from benchmarks.experiment.recording import Row
from heymoa.application.dto.live import ChangeDto, LiveSnapshotDto
from heymoa.domain.value_objects.proposals.change import Operation
from heymoa.domain.value_objects.proposals.proposal import ProposalKind
from tests.unit.benchmarks.live.scripted import (
    LIVE_SESSIONS,
    ScriptedClassifier,
    cite,
    create,
    run_session,
    update,
)

SESSION = LIVE_SESSIONS[0]


def _create_then_reaffirm(snapshot: LiveSnapshotDto) -> tuple[ChangeDto, ...]:
    first = snapshot.batch[0].sequence
    if snapshot.proposals:
        return (update(Operation.REAFFIRM, snapshot.proposals[0], cite(snapshot, first)),)
    return (create(ProposalKind.DECISION, snapshot.batch[0].text, cite(snapshot, first)),)


async def _run(session: TranscriptSession = SESSION) -> Row:
    return await run_session(session, ScriptedClassifier(_create_then_reaffirm))


async def test_앞_배치가_세운_명제가_다음_배치_분류기에_보인다() -> None:
    classifier = ScriptedClassifier(_create_then_reaffirm)
    await run_session(SESSION, classifier)
    assert classifier.seen[:2] == [0, 1]


async def test_기록이_원장이_근사임을_싣는다() -> None:
    assert (await _run())["ledger"]["approximate"] is True


async def test_배치마다_적용_뒤_원장_명제를_기록한다() -> None:
    row = await _run()
    assert [len(batch["proposals"]) for batch in row["batches"]] == [1] * len(row["batches"])


async def test_변경마다_건드린_명제_id_를_기록한다() -> None:
    first, second = (await _run())["batches"][:2]
    assert second["changes"][0]["proposal_ids"] == first["changes"][0]["proposal_ids"]


@pytest.mark.parametrize("session", LIVE_SESSIONS[:4], ids=lambda session: session.session_id)
async def test_가짜_분류기로_세션을_끝까지_돈다(session: TranscriptSession) -> None:
    assert (await _run(session))["ok"] is True
