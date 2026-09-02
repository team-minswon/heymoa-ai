"""fake 분류기로 세션 하나를 끝까지 재생합니다. API 호출이 없습니다.

여기서 증명하는 것은 둘입니다.
1. replay 가 만든 snapshot 이 **실제 계약 검증기**를 통과한다
2. 델타가 원장을 통해 다음 cycle 의 candidates 로 이어진다
"""

import pytest

from heymoa.application.dto.live import Change, Citation, ModelInput, Proposal
from heymoa.application.dto.live import Utterance as SpokenLine
from heymoa.application.dto.live_context import (
    ClassificationResult,
    ClassificationSnapshot,
    validate_snapshot,
)
from heymoa.domain.value_objects.change import CitationRole, Operation
from heymoa.domain.value_objects.live_batching import BatchGate
from heymoa.domain.value_objects.proposal import ProposalKind
from heymoa.infrastructure.llm.tokenizer import TiktokenCodec
from tests.replay.session import Utterance, replay_session

_SPEECH = (
    "지난 주 배포 회고부터 시작하겠습니다",
    "결제 API 오류율이 5퍼센트로 올라갔습니다",
    "원인은 재시도 로직이 빠진 것으로 보입니다",
    "그러면 재시도를 넣기로 결정하죠",
    "네 그렇게 하겠습니다",
    "배포 일정은 어떻게 되나요",
    "금요일 오후로 잡혀 있습니다",
    "QA 승인이 아직 안 나왔습니다",
    "그건 목요일까지 받기로 했습니다",
    "다음 안건으로 넘어가겠습니다",
)


def _utterances(count: int, *, gap_ms: int) -> list[Utterance]:
    return [
        Utterance(text=_SPEECH[index % len(_SPEECH)], finalized_after_ms=index * gap_ms)
        for index in range(count)
    ]


def _spoken(snapshot: ClassificationSnapshot) -> SpokenLine:
    segment = snapshot.batch[0]
    return SpokenLine(segment.segment_id, segment.sequence, segment.text, None)


def _result(changes: tuple[Change, ...], snapshot: ClassificationSnapshot) -> ClassificationResult:
    batch = tuple(SpokenLine(s.segment_id, s.sequence, s.text, None) for s in snapshot.batch)
    return ClassificationResult(
        model_input=ModelInput((), batch, ()),
        changes=changes,
        drops=(),
        raw_delta_count=len(changes),
        semantic_unit_count=len(changes),
        raw_delta_saturated=False,
        semantic_unit_saturated=False,
        model_version="fake",
        prompt_version="fake",
        tokenizer_version="fake",
        shortlist_version="v1",
    )


class _Recorder:
    """cycle 마다 snapshot 을 검증하고, 번갈아 CREATE 와 REAFFIRM 을 낸다."""

    def __init__(self) -> None:
        self.seen: list[ClassificationSnapshot] = []
        self._tokenizer = TiktokenCodec()

    async def __call__(self, snapshot: ClassificationSnapshot) -> ClassificationResult:
        validate_snapshot(snapshot, self._tokenizer)  # ★ 실제 계약 검증기
        self.seen.append(snapshot)
        citations = (Citation(_spoken(snapshot), CitationRole.SUPPORTS),)
        if not snapshot.candidates:
            delta = Change(
                output_ordinal=0,
                operation=Operation.CREATE,
                target=None,
                kind=ProposalKind.DECISION,
                content=f"cycle {len(self.seen)} 에서 만든 결정",
                citations=citations,
            )
        else:
            head = snapshot.candidates[0]
            delta = Change(
                output_ordinal=0,
                operation=Operation.REAFFIRM,
                target=Proposal(
                    head.proposal_id,
                    head.revision,
                    head.kind,
                    head.content,
                    False,
                    head.created_sequence,
                    head.last_evidence_sequence,
                ),
                kind=None,
                content=None,
                citations=citations,
            )
        return _result((delta,), snapshot)


@pytest.mark.asyncio
async def test_replay는_세션을_cycle로_나누고_계약을_지킨_snapshot을_낸다() -> None:
    recorder = _Recorder()

    report = await replay_session(
        _utterances(30, gap_ms=3_000),
        recorder,
        tokenizer=TiktokenCodec(),
    )

    assert report.utterances == 30
    assert report.cycles, "cycle 이 하나도 안 돌면 재생이 아니다"
    assert not report.ledger_violations
    assert all(cycle.error is None for cycle in report.cycles)

    covered = [
        seq for cycle in report.cycles for seq in range(cycle.from_sequence, cycle.to_sequence + 1)
    ]
    assert covered == list(range(1, 31)), "모든 전사가 정확히 한 번씩 분류돼야 한다"


@pytest.mark.asyncio
async def test_replay는_첫_cycle_이후_후보를_이어_넘긴다() -> None:
    recorder = _Recorder()

    report = await replay_session(
        _utterances(30, gap_ms=3_000),
        recorder,
        tokenizer=TiktokenCodec(),
    )

    assert report.cycles[0].candidates_before == 0, "첫 cycle 은 후보가 없다"
    assert all(cycle.candidates_before == 1 for cycle in report.cycles[1:]), (
        "델타가 원장을 거쳐 다음 snapshot 의 candidates 로 이어져야 한다"
    )
    (final,) = report.final_candidates
    assert final.revision == 1, "REAFFIRM 은 revision 을 올리지 않는다"
    assert final.last_evidence_sequence == report.cycles[-1].from_sequence


@pytest.mark.asyncio
async def test_말이_빠르면_TOKEN_게이트가_느리면_TIME_게이트가_터진다() -> None:
    fast = await replay_session(_utterances(40, gap_ms=200), _Recorder(), tokenizer=TiktokenCodec())
    slow = await replay_session(
        _utterances(40, gap_ms=8_000), _Recorder(), tokenizer=TiktokenCodec()
    )

    gates_fast = {cycle.gate for cycle in fast.cycles}
    gates_slow = {cycle.gate for cycle in slow.cycles}

    assert BatchGate.TOKEN in gates_fast, "발화가 촘촘하면 150 tok 임계가 먼저 닿는다"
    assert BatchGate.TIME in gates_slow, "발화가 성기면 15초 임계가 먼저 닿는다"
    assert len(slow.cycles) > len(fast.cycles), "TIME 게이트가 더 잘게 자른다"


@pytest.mark.asyncio
async def test_회의_종료_경계가_꼬리를_흘려보낸다() -> None:
    report = await replay_session(
        _utterances(3, gap_ms=1_000), _Recorder(), tokenizer=TiktokenCodec()
    )

    assert report.cycles, "150 tok 도 15초도 못 채운 짧은 세션도 분류돼야 한다"
    assert report.cycles[-1].gate is BatchGate.BOUNDARY
    assert report.cycles[-1].to_sequence == 3
